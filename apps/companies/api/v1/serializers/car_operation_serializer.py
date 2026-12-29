import math
from decimal import Decimal

from django.db import transaction
from django.db.models import F
from rest_framework import serializers

from apps.accounting.helpers import (
    generate_company_transaction,
    generate_station_transaction,
)
from apps.accounting.models import KhaznaTransaction
from apps.companies.api.v1.serializers.car_serializer import CarWithPlateInfoSerializer
from apps.companies.api.v1.serializers.company_serializer import CompanyNameSerializer
from apps.companies.api.v1.serializers.driver_serializer import SingleDriverSerializer
from apps.companies.locks import lock_car_for_spending
from apps.companies.models.operation_model import CarOperation
from apps.notifications.models import Notification
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.constants import SERVICE_UNIT_CHOICES
from apps.shared.locks import locked_status
from apps.stations.api.v1.serializers import (
    ServiceNameSerializer,
    SingleStationBranchSerializer,
)
from apps.stations.models.service_models import Service
from apps.stations.models.stations_models import StationBranch
from apps.users.models import CompanyUser, StationOwner, User
from apps.users.v1.serializers.station_serializer import WorkerWithBranchSerializer
from apps.users.v1.serializers.user_serializers import SingleUserSerializer


class ListCarOperationSerializer(serializers.ModelSerializer):
    car = CarWithPlateInfoSerializer()
    company = CompanyNameSerializer(source="car.branch.company")
    driver = SingleDriverSerializer()
    station_branch = SingleStationBranchSerializer()
    worker = WorkerWithBranchSerializer()
    service = ServiceNameSerializer()
    service_category = serializers.SerializerMethodField()
    created_by = SingleUserSerializer()
    updated_by = SingleUserSerializer()

    class Meta:
        model = CarOperation
        fields = [
            "id",
            "code",
            "status",
            "start_time",
            "end_time",
            "created",
            "duration",
            "cost",
            "company_cost",
            "station_cost",
            "profits",
            "amount",
            "unit",
            "fuel_type",
            "car",
            "company",
            "driver",
            "station_branch",
            "worker",
            "service",
            "car_meter",
            "motor_image",
            "fuel_image",
            "fuel_consumption_rate",
            "balance_source",
            "is_cloned",
            "service_category",
            "created_by",
            "updated_by",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["unit"] = SERVICE_UNIT_CHOICES.get(data["unit"], data["unit"])
        data["duration"] = math.ceil(instance.duration / 60)
        return data

    def get_service_category(self, obj):
        if obj.service and obj.service.type in [
            Service.ServiceType.PETROL,
            Service.ServiceType.DIESEL,
        ]:
            return "خدمات بترولية"
        return "خدمات أخرى"


class ListCompanyCarOperationSerializer(ListCarOperationSerializer):
    class Meta:
        model = CarOperation
        fields = [
            "id",
            "code",
            "status",
            "start_time",
            "end_time",
            "created",
            "duration",
            "cost",
            "company_cost",
            "station_cost",
            "amount",
            "unit",
            "fuel_type",
            "car",
            "company",
            "driver",
            "station_branch",
            "worker",
            "service",
            "car_meter",
            "motor_image",
            "fuel_image",
            "fuel_consumption_rate",
            "balance_source",
            "is_cloned",
            "service_category",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["unit"] = SERVICE_UNIT_CHOICES.get(data["unit"], data["unit"])
        data["duration"] = math.ceil(instance.duration / 60)
        return data

    def get_service_category(self, obj):
        if obj.service and obj.service.type in [
            Service.ServiceType.PETROL,
            Service.ServiceType.DIESEL,
        ]:
            return "خدمات بترولية"
        # Company querysets are petrol/diesel only.
        return "خدمات أخرى"  # pragma: no cover


class SingleCarOperationSerializer(ListCarOperationSerializer):
    pass


class ListCompanyHomeCarOperationSerializer(serializers.ModelSerializer):
    car = CarWithPlateInfoSerializer()

    class Meta:
        model = CarOperation
        fields = [
            "id",
            "car",
            "start_time",
            "cost",
            "company_cost",
            "amount",
            "unit",
            "is_cloned",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["unit"] = SERVICE_UNIT_CHOICES.get(data["unit"], data["unit"])
        return data


class ListStationCarOperationSerializer(serializers.ModelSerializer):
    car = serializers.SerializerMethodField()
    worker = WorkerWithBranchSerializer()
    service = ServiceNameSerializer()
    company_name = serializers.CharField(source="driver.branch.company.name")
    service_category = serializers.SerializerMethodField()

    class Meta:
        model = CarOperation
        fields = [
            "id",
            "car",
            "cost",
            "station_cost",
            "start_time",
            "end_time",
            "created",
            "duration",
            "amount",
            "unit",
            "status",
            "service",
            "service_category",
            "worker",
            "driver",
            "company_name",
            "motor_image",
            "fuel_image",
            "balance_source",
            "is_cloned",
        ]
        # taken from the car, never from the request
        read_only_fields = ["balance_source"]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["unit"] = SERVICE_UNIT_CHOICES.get(data["unit"], data["unit"])
        data["duration"] = math.ceil(instance.duration / 60)
        return data

    def get_service_category(self, obj):
        if obj.service and obj.service.type in [
            Service.ServiceType.PETROL,
            Service.ServiceType.DIESEL,
        ]:
            return "خدمات بترولية"
        return "خدمات أخرى"

    def get_car(self, obj):
        car = obj.car
        company_branch = car.branch
        if obj.service:
            liter_cost = (
                obj.service.cost * company_branch.fees / 100
            ) + obj.service.cost

            liters_count = (
                car.permitted_fuel_amount
                if car.permitted_fuel_amount
                else car.tank_capacity
            )
            available_liters = math.floor(car.available_balance / liter_cost)
            available_liters = min(liters_count, available_liters)
        else:
            available_liters = 0
            liter_cost = 0

        return {
            "plate_number": car.plate_number,
            "plate_character": car.plate_character,
            "plate_color": car.plate_color,
            "fuel_type": car.fuel_type,
            "liter_count": available_liters,
            "cost": available_liters * liter_cost,
            "code": obj.code,
            "id": obj.id,
        }


class CarOperationSerializer(serializers.ModelSerializer):
    service = serializers.PrimaryKeyRelatedField(
        queryset=Service.objects.all(), write_only=True, required=True
    )

    class Meta:
        model = CarOperation
        exclude = [
            "code",
            "duration",
            "created_by",
            "updated_by",
            # written only by the admin clone
            "cloned_from",
        ]
        # taken from the car when the operation is saved
        read_only_fields = ["balance_source"]

    def validate(self, attrs):
        super().validate(attrs)
        # check service in station bramch service
        station_branch = attrs.get("station_branch")
        service = attrs.get("service")

        if station_branch.station_branch_services.filter(id=service.id):
            raise CustomValidationError("Service not found in station branch")
        car = attrs.get("car")
        if attrs.get("car_meter") < car.last_meter:
            raise CustomValidationError(
                "العداد الحالي يجب ان يكون اكبر من العداد السابق"
            )

        return attrs


class CreateCarOperationSerializer(CarOperationSerializer):

    @transaction.atomic
    def create(self, validated_data):
        # The balance is checked and then charged: hold the rows that pay for
        # the car so a concurrent operation waits instead of spending the same
        # money, and work on the car as it is now, not as validation read it.
        validated_data["car"] = lock_car_for_spending(validated_data["car"].id)
        if validated_data["car_meter"] < validated_data["car"].last_meter:
            raise CustomValidationError(
                "العداد الحالي يجب ان يكون اكبر من العداد السابق"
            )
        # validated_data["status"] = CarOperation.OperationStatus.COMPLETED
        # validated_data["start_time"] = timezone.localtime()
        # validated_data["end_time"] = timezone.localtime() + timedelta(seconds=5)
        validated_data["duration"] = (
            validated_data["end_time"] - validated_data["start_time"]
        )
        validated_data["duration"] = validated_data["duration"].total_seconds()
        validated_data["unit"] = validated_data["service"].unit

        car = validated_data["car"]
        car_tank_capacity = (
            car.permitted_fuel_amount
            if car.permitted_fuel_amount
            else car.tank_capacity
        )
        service = validated_data["service"]
        company_liter_cost = service.cost * (car.branch.fees / 100) + service.cost
        available_liters = math.floor(car.available_balance / company_liter_cost)
        available_liters = min(car_tank_capacity, available_liters)
        if validated_data["amount"] > available_liters:
            raise CustomValidationError(
                message=f"الكمية المطلوبة اكبر من الحد الأقصى {available_liters}",
                code="not_found",
            )

        validated_data["cost"] = round(
            Decimal(validated_data["amount"]) * Decimal(service.cost),
            2,
        )
        validated_data["company_cost"] = round(
            Decimal(validated_data["amount"]) * Decimal(company_liter_cost),
            2,
        )
        worker = validated_data["worker"]
        validated_data["station_cost"] = round(
            Decimal(validated_data["amount"])
            * Decimal(service.cost + worker.station_branch.fees),
            2,
        )
        validated_data["profits"] = round(
            validated_data["company_cost"] - validated_data["station_cost"], 2
        )

        if car.is_with_odometer:
            car.fuel_consumption_rate = (
                validated_data["car_meter"] - car.last_meter
            ) / validated_data["amount"]

        validated_data["car_first_meter"] = (
            car.last_meter if car.last_meter > 0 else validated_data["car_meter"]
        )

        car.last_meter = validated_data["car_meter"]
        car.save()
        car.deduct_balance(validated_data["company_cost"])
        request = self.context["request"]
        station_id = worker.station_branch.station_id
        if (
            "status" in validated_data
            and validated_data["status"] == CarOperation.OperationStatus.COMPLETED
        ):
            station_branch = worker.station_branch
            StationBranch.objects.filter(pk=station_branch.pk).update(
                balance=F("balance") - validated_data["station_cost"]
            )
            station_branch.refresh_from_db(fields=["balance"])
            generate_station_transaction(
                station_id=station_id,
                station_branch_id=worker.station_branch_id,
                amount=validated_data["station_cost"],
                status=KhaznaTransaction.TransactionStatus.APPROVED,
                description=f"تم تفويل سيارة رقم {car.plate} بعدد {validated_data['amount']} لتر",  # noqa
                created_by_id=worker.id,
                is_internal=False,
                balance_holder=station_branch,
            )

            # send notifications for station users
            message = f"تم تفويل سيارة رقم {car.plate} بعدد {validated_data['amount']} لتر"  # noqa
            notification_users = []
            notification_users.extend(
                list(
                    StationOwner.objects.filter(
                        station_id=station_id, role=StationOwner.UserRoles.StationOwner
                    ).values_list("id", flat=True)
                )
            )
            notification_users.extend(
                list(
                    StationOwner.objects.filter(
                        station_id=station_id,
                        role=User.UserRoles.StationBranchManager,
                        station_branch_managers__station_branch=worker.station_branch_id,
                    ).values_list("id", flat=True)
                )
            )
            notification_users.append(worker.id)

            for user_id in notification_users:
                Notification.objects.create(
                    user_id=user_id,
                    title=message,
                    description=message,
                    type=Notification.NotificationType.MONEY,
                )

            # send notfication for company user
            company_id = car.branch.company_id
            generate_company_transaction(
                company_id=company_id,
                company_branch_id=car.branch_id,
                amount=validated_data["company_cost"],
                status=KhaznaTransaction.TransactionStatus.APPROVED,
                description=f"تم تفويل سيارة رقم {car.plate} بعدد {validated_data['amount']} لتر",  # noqa
                created_by_id=request.user.id,
                is_internal=True,
                balance_holder=car.balance_holder,
            )
            message = (
                f"تم تفويل سيارة رقم {car.plate} بعدد {validated_data['amount']} لتر "  # noqa
                f"وخصم مبلغ بمقدار {validated_data['company_cost']:.2f} جنية من {car.balance_source_name}"  # noqa
            )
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

            for user_id in notification_users:
                Notification.objects.create(
                    user_id=user_id,
                    title=message,
                    description=message,
                    type=Notification.NotificationType.MONEY,
                )

        return super().create(validated_data)


class UpdateCarOperationSerializer(CarOperationSerializer):

    def update(self, instance, validated_data):
        if instance.status in [
            CarOperation.OperationStatus.COMPLETED,
            CarOperation.OperationStatus.CANCELLED,
        ]:
            raise CustomValidationError("لا يمكن تحديث العملية بالفعل أنها منتهية")

        with transaction.atomic():
            # Two requests completing the same operation must not both charge
            # it: the second one waits here and then sees it finished.
            if locked_status(instance) in [
                CarOperation.OperationStatus.COMPLETED,
                CarOperation.OperationStatus.CANCELLED,
            ]:
                raise CustomValidationError("لا يمكن تحديث العملية بالفعل أنها منتهية")
            car_operation = super().update(instance, validated_data)
            if car_operation.status == CarOperation.OperationStatus.COMPLETED:
                worker = car_operation.worker
                car = car_operation.car
                station_id = car_operation.station_branch.station_id
                request = self.context["request"]
                station_branch = worker.station_branch
                StationBranch.objects.filter(pk=station_branch.pk).update(
                    balance=F("balance") - car_operation.station_cost
                )
                station_branch.refresh_from_db(fields=["balance"])
                generate_station_transaction(
                    station_id=station_id,
                    station_branch_id=car_operation.station_branch_id,
                    amount=car_operation.station_cost,
                    status=KhaznaTransaction.TransactionStatus.APPROVED,
                    description=f"تم تفويل سيارة رقم {car.plate} بعدد {car_operation.amount} لتر",  # noqa
                    created_by_id=request.user.id,
                    is_internal=False,
                    balance_holder=station_branch,
                )

                # send notifications for station users
                message = f"تم تفويل سيارة رقم {car.plate} بعدد {car_operation.amount} لتر"  # noqa
                notification_users = []
                notification_users.extend(
                    list(
                        StationOwner.objects.filter(
                            station_id=station_id,
                            role=StationOwner.UserRoles.StationOwner,
                        ).values_list("id", flat=True)
                    )
                )
                notification_users.extend(
                    list(
                        StationOwner.objects.filter(
                            station_id=station_id,
                            role=User.UserRoles.StationBranchManager,
                            station_branch_managers__station_branch=worker.station_branch_id,
                        ).values_list("id", flat=True)
                    )
                )
                notification_users.append(worker.id)

                for user_id in notification_users:
                    Notification.objects.create(
                        user_id=user_id,
                        title=message,
                        description=message,
                        type=Notification.NotificationType.MONEY,
                    )

                # send notfication for company user
                company_id = car.branch.company_id
                generate_company_transaction(
                    company_id=company_id,
                    company_branch_id=car.branch_id,
                    amount=car_operation.company_cost,
                    status=KhaznaTransaction.TransactionStatus.APPROVED,
                    description=f"تم تفويل سيارة رقم {car.plate} بعدد {car_operation.amount} لتر",  # noqa
                    created_by_id=request.user.id,
                    is_internal=True,
                    balance_holder=car.balance_holder,
                )
                message = (
                    f"تم تفويل سيارة رقم {car.plate} بعدد {car_operation.amount} لتر "  # noqa
                    f"وخصم مبلغ بمقدار {car_operation.company_cost:.2f} جنية من {car.balance_source_name}"  # noqa
                )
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
                        ).values_list("id", flat=True)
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
        return car_operation
