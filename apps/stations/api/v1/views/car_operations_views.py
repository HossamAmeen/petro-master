import logging
import math
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from django.utils import timezone
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounting.helpers import (
    generate_company_transaction,
    generate_station_transaction,
)
from apps.accounting.models import KhaznaTransaction
from apps.companies.locks import lock_car_for_spending
from apps.companies.models.operation_model import CarOperation
from apps.notifications.models import Notification
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.permissions import CustomerSupportReadOnlyPermission
from apps.stations.api.station_serializers.car_operation_serializer import (
    updateStationGasCarOperationSerializer,
    updateStationOtherCarOperationSerializer,
)
from apps.stations.models.service_models import Service
from apps.stations.models.stations_models import StationBranch
from apps.users.models import CompanyUser, StationOwner

logger = logging.getLogger(__name__)


class StationGasOperationAPIView(APIView):
    permission_classes = [IsAuthenticated, CustomerSupportReadOnlyPermission]
    # Longest time allowed between `start_time` and `amount`; None for no limit.
    max_fueling_time = None

    @extend_schema(
        request=updateStationGasCarOperationSerializer,
        responses={200: updateStationGasCarOperationSerializer},
    )
    @transaction.atomic
    def patch(self, request, pk, *args, **kwargs):
        # Locked so two requests finishing the same operation cannot both
        # charge it: the second waits, then no longer matches the status.
        car_opertion = (
            CarOperation.objects.select_for_update()
            .filter(
                id=pk,
                status__in=[
                    CarOperation.OperationStatus.PENDING,
                    CarOperation.OperationStatus.IN_PROGRESS,
                ],
                worker_id=request.user.id,
            )
            .first()
        )
        if not car_opertion:
            raise CustomValidationError(
                message="هذا العمليه غير موجوده او انتهت بالفعل", code="not_found"
            )
        serializer = updateStationGasCarOperationSerializer(
            car_opertion, data=request.data, partial=True
        )
        if serializer.is_valid():
            status = CarOperation.OperationStatus.PENDING
            if "car_meter" in serializer.validated_data:
                car = car_opertion.car
                if car.is_with_odometer:
                    if serializer.validated_data["car_meter"] < car.last_meter:
                        raise CustomValidationError(
                            message="العداد الحالي يجب ان يكون اكبر من العداد السابق",
                            code="not_found",
                        )
                status = CarOperation.OperationStatus.IN_PROGRESS
                serializer.save(status=status)

            elif "amount" in serializer.validated_data:
                if not car_opertion.start_time:
                    raise CustomValidationError(
                        message="يجب تحديد الوقت البدء", code="not_found"
                    )
                end_time = timezone.localtime()
                if (
                    self.max_fueling_time is not None
                    and end_time > car_opertion.start_time + self.max_fueling_time
                ):
                    raise CustomValidationError(
                        message="الوقت الانتهاء يجب ان يكون اقل من 60 ثانية",
                        code="not_found",
                    )
                # checked and then charged: hold the paying rows
                car = lock_car_for_spending(car_opertion.car_id)
                car_tank_capacity = (
                    car.permitted_fuel_amount
                    if car.permitted_fuel_amount
                    else car.tank_capacity
                )
                company_liter_cost = (
                    car_opertion.service.cost * (car.branch.fees / 100)
                    + car_opertion.service.cost
                )
                available_liters = math.floor(
                    car.available_balance / company_liter_cost
                )
                available_liters = min(car_tank_capacity, available_liters)
                if serializer.validated_data["amount"] > available_liters:
                    raise CustomValidationError(
                        message="الكمية المطلوبة اكبر من الحد الأقصى", code="not_found"
                    )
                if car_opertion.car_meter is None:
                    raise CustomValidationError(
                        message="يجب ادخال قراءة العداد اولا",
                        code="car_meter_required",
                    )

                status = CarOperation.OperationStatus.COMPLETED
                duration = (end_time - car_opertion.created).total_seconds()
                cost = round(
                    Decimal(serializer.validated_data["amount"])
                    * Decimal(car_opertion.service.cost),
                    2,
                )
                company_cost = round(
                    Decimal(serializer.validated_data["amount"])
                    * Decimal(company_liter_cost),
                    2,
                )
                worker = car_opertion.worker
                station_cost = round(
                    Decimal(serializer.validated_data["amount"])
                    * Decimal(car_opertion.service.cost + worker.station_branch.fees),
                    2,
                )
                profits = round(company_cost - station_cost, 2)

                if car.is_with_odometer:
                    car.fuel_consumption_rate = (
                        car_opertion.car_meter - car.last_meter
                    ) / serializer.validated_data["amount"]

                serializer.save(
                    end_time=end_time,
                    status=status,
                    duration=duration,
                    cost=cost,
                    car_first_meter=car.last_meter,
                    company_cost=company_cost,
                    station_cost=station_cost,
                    profits=profits,
                    unit=Service.ServiceUnit.LITRE,
                    fuel_consumption_rate=car.fuel_consumption_rate,
                )

                car.is_blocked_balance_update = False
                car.last_meter = car_opertion.car_meter
                car.save(
                    update_fields=[
                        "is_blocked_balance_update",
                        "last_meter",
                        "fuel_consumption_rate",
                    ]
                )
                car.deduct_balance(company_cost)
                car_opertion.charged_from(car)

                company_id = car.branch.company_id
                notification_users = list(
                    CompanyUser.objects.filter(
                        company_id=company_id, role=CompanyUser.UserRoles.CompanyOwner
                    ).values_list("id", flat=True)
                )
                notification_users.extend(
                    list(
                        CompanyUser.objects.filter(
                            company_id=company_id,
                            role=CompanyUser.UserRoles.CompanyBranchManager,
                            company_branch_managers__company_branch=car.branch_id,
                        ).values_list("id", flat=True)
                    )
                )
                if (
                    car.next_oil_change_km
                    and car.next_oil_change_km > 0
                    and car.next_oil_change_km <= car.last_meter
                ):
                    # send notification to company owner to change oil for this car in arabic
                    message = f"يجب تغيير زيت السيارة رقم {car.plate} بعدد {car_opertion.amount} لتر"
                    for user_id in notification_users:
                        Notification.objects.create(
                            user_id=user_id,
                            title=message,
                            description=message,
                            type=Notification.NotificationType.GENERAL,
                        )

                station_id = request.station_id
                station_branch = worker.station_branch
                station_branch.balance = F("balance") - station_cost
                station_branch.save()
                generate_station_transaction(
                    station_id=station_id,
                    station_branch_id=worker.station_branch_id,
                    amount=station_cost,
                    status=KhaznaTransaction.TransactionStatus.APPROVED,
                    description=f"تم تفويل سيارة رقم {car.plate} بعدد {car_opertion.amount} لتر",
                    created_by_id=request.user.id,
                    is_internal=False,
                    balance_holder=station_branch,
                )

                # send notifications for station users
                message = f"تم تفويل سيارة رقم {car_opertion.car.plate} بعدد {car_opertion.amount} لتر"
                notification_users = list(
                    StationOwner.objects.filter(station_id=station_id).values_list(
                        "id", flat=True
                    )
                )
                notification_users.append(request.user.id)
                for user_id in notification_users:
                    Notification.objects.create(
                        user_id=user_id,
                        title=message,
                        description=message,
                        type=Notification.NotificationType.MONEY,
                    )

                # send notfication for company user
                generate_company_transaction(
                    company_id=company_id,
                    company_branch_id=car.branch_id,
                    amount=company_cost,
                    status=KhaznaTransaction.TransactionStatus.APPROVED,
                    description=f"تم تفويل سيارة رقم {car_opertion.car.plate} بعدد {car_opertion.amount} لتر",
                    created_by_id=request.user.id,
                    is_internal=True,
                    balance_holder=car.balance_holder,
                )
                message = (
                    f"تم تفويل سيارة رقم {car_opertion.car.plate} بعدد {car_opertion.amount} لتر "
                    f"وخصم مبلغ بمقدار {car_opertion.company_cost:.2f} جنية من {car.balance_source_name}"  # noqa
                )
                notification_users = []
                try:
                    notification_users = list(
                        CompanyUser.objects.filter(
                            company_id=company_id,
                            company_branch_managers__company_branch=car.branch_id,
                        ).values_list("id", flat=True)
                    )
                # defensive, the query can't raise.
                except Exception as e:  # pragma: no cover
                    logger.error(e)
                notification_users.append(request.user.id)
                for user_id in notification_users:
                    Notification.objects.create(
                        user_id=user_id,
                        title=message,
                        description=message,
                        type=Notification.NotificationType.MONEY,
                    )

                return Response(serializer.data)
            elif "start_time" in serializer.validated_data:
                car_opertion.start_time = timezone.localtime()
                car_opertion.save()
            return Response(serializer.data)

        raise CustomValidationError(serializer.errors)

    @transaction.atomic
    def delete(self, request, pk, *args, **kwargs):
        car_opertion = CarOperation.objects.filter(
            id=pk,
            status__in=[
                CarOperation.OperationStatus.PENDING,
                CarOperation.OperationStatus.IN_PROGRESS,
            ],
            worker_id=request.user.id,
        ).first()
        if not car_opertion:
            raise CustomValidationError(
                message="هذا العمليه غير موجوده او انتهت بالفعل", code="not_found"
            )
        car_opertion.delete()
        car = car_opertion.car
        car.is_blocked_balance_update = False
        car.save()
        return Response(status=status.HTTP_204_NO_CONTENT)


class StationOtherOperationAPIView(APIView):
    permission_classes = [IsAuthenticated, CustomerSupportReadOnlyPermission]

    @extend_schema(
        request=updateStationOtherCarOperationSerializer,
        responses={
            200: OpenApiResponse(
                response={
                    "type": "object",
                    "properties": {
                        "message": {"type": "string"},
                    },
                },
                description="",
            )
        },
    )
    @transaction.atomic
    def patch(self, request, pk, *args, **kwargs):
        car_operation = (
            CarOperation.objects.select_for_update()
            .filter(
                id=pk,
                status__in=[
                    CarOperation.OperationStatus.PENDING,
                    CarOperation.OperationStatus.IN_PROGRESS,
                ],
                worker_id=request.user.id,
                service__isnull=True,
            )
            .first()
        )
        if not car_operation:
            raise CustomValidationError(
                {
                    "error": " هذا العمليه غير موجوده او انتهت بالفعل او لا يوجد بها خدمه محدده"
                },
                code="not_found",
            )
        station_branch = request.user.worker.station_branch
        serializer = updateStationOtherCarOperationSerializer(
            car_operation,
            data=request.data,
            context={"station_branch_id": station_branch.id},
        )
        if serializer.is_valid():
            serializer.save(status=CarOperation.OperationStatus.COMPLETED)
            # checked and then charged: hold the paying rows
            car = lock_car_for_spending(car_operation.car_id)
            company_branch = car.branch
            cost = serializer.validated_data["cost"]
            company_cost = round(
                cost + cost * company_branch.other_service_fees / 100, 2
            )
            if car.available_balance < company_cost:
                raise CustomValidationError(
                    {"error": car.not_enough_balance_message},
                    code="not_enough_balance",
                    errors=[],
                    status_code=status.HTTP_400_BAD_REQUEST,
                )
            car.is_blocked_balance_update = False
            car.save(update_fields=["is_blocked_balance_update"])
            car.deduct_balance(company_cost)
            car_operation.charged_from(car)

            station_cost = round(
                cost - cost * station_branch.other_service_fees / 100, 2
            )
            car_operation.company_cost = company_cost
            car_operation.station_cost = station_cost
            car_operation.profits = company_cost - station_cost
            car_operation.save(
                update_fields=["company_cost", "station_cost", "profits"]
            )
            StationBranch.objects.filter(id=station_branch.id).update(
                balance=F("balance") - station_cost
            )
            generate_station_transaction(
                station_id=station_branch.station_id,
                station_branch_id=station_branch.id,
                amount=station_cost,
                status=KhaznaTransaction.TransactionStatus.APPROVED,
                description=f"تم اضافة الخدمه بنجاح الي السيارة رقم {car.plate}",
                created_by_id=request.user.id,
                is_internal=False,
                balance_holder=station_branch,
            )
            # send notifications for station users
            message = f"تم اضافة الخدمه {serializer.data['service_name']} بنجاح الي السيارة رقم {car.plate} بقيمة {station_cost:.2f} جنية"  # noqa
            notification_users = list(
                StationOwner.objects.filter(
                    station_id=station_branch.station_id
                ).values_list("id", flat=True)
            )
            notification_users.append(request.user.id)
            for user_id in notification_users:
                Notification.objects.create(
                    user_id=user_id,
                    title=message,
                    description=message,
                    type=Notification.NotificationType.MONEY,
                )
            # send notfication for company user
            company_id = company_branch.company_id
            generate_company_transaction(
                company_id=company_id,
                company_branch_id=company_branch.id,
                amount=company_cost,
                status=KhaznaTransaction.TransactionStatus.APPROVED,
                description=f"تم اضافة الخدمه {serializer.data['service_name']} بنجاح الي السيارة رقم {car.plate}",
                created_by_id=request.user.id,
                is_internal=False,
                balance_holder=car.balance_holder,
            )
            message = f"تم اضافة الخدمه {serializer.data['service_name']} بنجاح الي السيارة رقم {car.plate} بقيمة {company_cost:.2f} جنية وتم الخصم من {car.balance_source_name}"  # noqa
            notification_users = list(
                CompanyUser.objects.filter(company_id=company_id).values_list(
                    "id", flat=True
                )
            )
            notification_users.append(request.user.id)
            for user_id in notification_users:
                Notification.objects.create(
                    user_id=user_id,
                    title=message,
                    description=message,
                    type=Notification.NotificationType.MONEY,
                )
            return Response({"message": "تم اضافة الخدمه بنجاح"})
        raise CustomValidationError(serializer.errors)

    def delete(self, request, pk, *args, **kwargs):
        car_opertion = CarOperation.objects.filter(
            id=pk,
            status__in=[
                CarOperation.OperationStatus.PENDING,
                CarOperation.OperationStatus.IN_PROGRESS,
            ],
            worker_id=request.user.id,
            service__isnull=True,
        ).first()
        if not car_opertion:
            raise CustomValidationError(
                {
                    "error": " هذا العمليه غير موجوده او انتهت بالفعل او لا يوجد بها خدمه محدده"
                },
                code="not_found",
            )
        car_opertion.delete()

        car = car_opertion.car
        car.is_blocked_balance_update = False
        car.save()

        return Response(status=status.HTTP_204_NO_CONTENT)
