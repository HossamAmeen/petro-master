from datetime import date

from django.db.models import (
    Count,
    DecimalField,
    F,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
)
from django.db.models.functions import Coalesce
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
)
from rest_framework import viewsets
from rest_framework.filters import SearchFilter
from rest_framework.generics import ListAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView, Response

from apps.companies.api.v1.filters import CarOperationFilter
from apps.companies.api.v1.serializers.car_operation_serializer import (
    ListStationCarOperationSerializer,
)
from apps.companies.helper import balance_source_value
from apps.companies.models.company_cash_models import CompanyCashRequest
from apps.companies.models.company_models import Car
from apps.companies.models.operation_model import CarOperation
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.mixins.inject_user_mixins import InjectUserMixin
from apps.shared.permissions import (
    CustomerSupportReadOnlyPermission,
    DashboardPermission,
    EitherPermission,
    StationPermission,
)
from apps.stations.api.station_serializers.car_operation_serializer import (
    ListStationHomeCarOperationSerializer,
)
from apps.stations.api.station_serializers.home_serializers import (
    ListStationReportsSerializer,
)
from apps.stations.api.station_serializers.station_serailizers import (
    StationCreationSerializer,
    StationUpdateSerializer,
)
from apps.stations.api.v1.serializers import ListStationSerializer
from apps.stations.filters import StationFilter
from apps.stations.models.service_models import Service
from apps.stations.models.stations_models import Station, StationBranch
from apps.users.models import StationBranchManager, StationOwner, User, Worker


def branches_balance_subquery():
    """Sum of a station's branch balances, 0 when it has no branches.

    A subquery, because summing over joined branches, workers, managers and
    services repeats every balance once per joined row.
    """
    money = DecimalField(max_digits=12, decimal_places=2)
    return Coalesce(
        Subquery(
            StationBranch.objects.filter(station_id=OuterRef("pk"))
            .values("station_id")
            .annotate(total=Sum("balance"))
            .values("total")[:1]
        ),
        Value(0, output_field=money),
        output_field=money,
    )


class StationViewSet(InjectUserMixin, viewsets.ModelViewSet):
    queryset = (
        Station.objects.select_related("district")
        .prefetch_related("branches")
        .annotate(
            branches_count=Count("branches", distinct=True),
            services_count=Count("branches__station_branch_services", distinct=True),
            managers_count=Count("branches__managers", distinct=True),
            workers_count=Count("branches__workers", distinct=True),
            total_balance=F("balance") + branches_balance_subquery(),
        )
        .order_by("-id")
    )
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = StationFilter
    search_fields = ["name", "address", "district__name"]
    ordering_fields = ["id", "name", "address", "district__name"]
    ordering = ["-id"]

    def get_serializer_class(self):
        if self.action == "create":
            return StationCreationSerializer
        if self.action == "partial_update":
            return StationUpdateSerializer
        return ListStationSerializer

    def get_permissions(self):
        if self.action in ["create", "list"]:
            permissions = [IsAuthenticated(), DashboardPermission()]
        elif self.action in ["partial_update", "retrieve"]:
            permissions = [
                IsAuthenticated(),
                EitherPermission([DashboardPermission, StationPermission]),
            ]
        else:
            permissions = super().get_permissions()
        return [*permissions, CustomerSupportReadOnlyPermission()]

    # How a branch-level role reaches its station. Matched through a subquery so
    # the join does not multiply the aggregates annotated on `queryset`.
    BRANCH_STAFF_STATION_LOOKUPS = {
        User.UserRoles.StationBranchManager: "branches__managers__user_id",
        User.UserRoles.StationWorker: "branches__workers__id",
    }

    def get_queryset(self):
        user = self.request.user
        if user.role == User.UserRoles.StationOwner:
            return self.queryset.filter(id=self.request.station_id)
        lookup = self.BRANCH_STAFF_STATION_LOOKUPS.get(user.role)
        if lookup is None:
            return self.queryset
        own_stations = Station.objects.filter(**{lookup: user.id})
        return self.queryset.filter(id__in=own_stations.values("id"))

    def perform_destroy(self, instance):
        if CarOperation.objects.filter(station_branch__station=instance).exists():
            raise CustomValidationError(
                message="لا يمكن حذف المحطة لوجود عمليات مرتبطة بها",
                code="has_operations",
            )
        instance.delete()


class StationHomeAPIView(APIView):
    permission_classes = [IsAuthenticated, StationPermission]

    def get(self, request):
        operation_filter = Q()
        manager_count = 0
        branch_count = 0
        workers_count = 0
        if request.user.role == User.UserRoles.StationOwner:
            operation_filter = Q(station_branch__station_id=request.station_id)
            manager_count = StationOwner.objects.filter(
                station_id=request.station_id, role=User.UserRoles.StationBranchManager
            ).count()
            branch_count = StationBranch.objects.filter(
                station_id=request.station_id
            ).count()
            workers_count = Worker.objects.filter(
                station_branch__station_id=request.station_id
            ).count()
        if request.user.role == User.UserRoles.StationBranchManager:
            branches_list = list(
                StationBranchManager.objects.filter(user=request.user).values_list(
                    "station_branch_id", flat=True
                )
            )
            manager_count = (
                StationBranchManager.objects.filter(station_branch__in=branches_list)
                .exclude(user=request.user)
                .count()
            )
            branch_count = len(branches_list)
            workers_count = Worker.objects.filter(
                station_branch__id__in=branches_list
            ).count()
            operation_filter = Q(station_branch__in=branches_list)
        if request.user.role == User.UserRoles.StationWorker:
            operation_filter = Q(worker=request.user)

        station = Station.objects.filter(id=request.station_id).first()

        if request.user.role == User.UserRoles.StationOwner:
            base_balance = station.balance

            branches_balance = (
                StationBranch.objects.filter(station_id=request.station_id)
                .aggregate(balance=Sum("balance"))
                .get("balance")
            )

            distributed_balance = branches_balance or 0
            total_balance = base_balance + distributed_balance

        if request.user.role == User.UserRoles.StationBranchManager:
            branches_balance = (
                StationBranch.objects.filter(managers__user=request.user)
                .aggregate(balance=Sum("balance"))
                .get("balance")
            )

            base_balance = branches_balance or 0

            distributed_balance = branches_balance or 0
            # both are the managed branches' money, so it is counted once
            total_balance = base_balance
        if request.user.role == User.UserRoles.StationWorker:
            base_balance = 0
            total_balance = 0
            distributed_balance = 0
            branches_balance = 0

        last_operations = (
            CarOperation.objects.select_related(
                "car__branch__company",
                "driver",
                "station_branch",
                "worker__station_branch",
                "service",
            )
            .filter(operation_filter)
            .order_by("-id")[:5]
        )

        response_data = {
            "id": station.id,
            "station_branch_id": (
                request.user.worker.station_branch_id
                if request.user.role == User.UserRoles.StationWorker
                else None
            ),
            "name": station.name,
            "station_name": station.name,
            "user_name": request.user.name,
            "address": station.address,
            "balance": base_balance,
            "branches_balance": branches_balance,
            "distributed_balance": distributed_balance,
            "total_balance": total_balance,
            "workers_count": workers_count,
            "managers_count": manager_count,
            "branches_count": branch_count,
            "last_operations": ListStationHomeCarOperationSerializer(
                last_operations, many=True, context={"request": request}
            ).data,
        }
        return Response(response_data)


class StationOperationsAPIView(ListAPIView):
    permission_classes = [IsAuthenticated, StationPermission]
    queryset = CarOperation.objects.select_related(
        "car__branch", "driver", "station_branch", "worker__station_branch", "service"
    ).order_by("-id")
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = CarOperationFilter
    serializer_class = ListStationCarOperationSerializer
    search_fields = [
        "code",
        "car__code",
        "driver__name",
        "station_branch__name",
        "worker__name",
    ]

    def get_queryset(self):
        if self.request.user.role == User.UserRoles.StationOwner:
            self.queryset = self.queryset.filter(
                station_branch__station_id=self.request.station_id
            )
        if self.request.user.role == User.UserRoles.StationBranchManager:
            self.queryset = self.queryset.filter(
                station_branch__managers__user=self.request.user
            )
        if self.request.user.role == User.UserRoles.StationWorker:
            self.queryset = self.queryset.filter(worker=self.request.user)
        return self.queryset

    def list(self, request):
        queryset = self.filter_queryset(self.get_queryset())
        petrol_service_balance = (
            queryset.filter(
                service__type__in=[
                    Service.ServiceType.PETROL,
                    Service.ServiceType.DIESEL,
                ]
            ).aggregate(total_balance=Sum("station_cost"))["total_balance"]
            or 0
        )
        other_service_balance = (
            queryset.filter(
                service__type__in=[Service.ServiceType.WASH, Service.ServiceType.OTHER]
            ).aggregate(total_balance=Sum("station_cost"))["total_balance"]
            or 0
        )
        page = self.paginate_queryset(queryset)

        serializer = self.get_serializer(page, many=True)
        response = self.get_paginated_response(serializer.data)
        station = Station.objects.filter(id=self.request.station_id).first()
        response.data["current_balance"] = station.balance
        response.data["petrol_balance"] = petrol_service_balance
        response.data["other_balance"] = other_service_balance
        response.data["total_balance"] = petrol_service_balance + other_service_balance
        return response


class StationReportsAPIView(APIView):
    permission_classes = [IsAuthenticated, StationPermission]

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="date_from",
                type=OpenApiTypes.DATE,
                location=OpenApiParameter.QUERY,
                description="Filter by date from example date_from=YYYY-MM-DD",
            ),
            OpenApiParameter(
                name="date_to",
                type=OpenApiTypes.DATE,
                location=OpenApiParameter.QUERY,
                description="Filter by date to example date_to=YYYY-MM-DD",
            ),
            OpenApiParameter(
                name="time_from",
                type=OpenApiTypes.TIME,
                location=OpenApiParameter.QUERY,
                description="Filter by time from example time_from=HH:MM:SS",
            ),
            OpenApiParameter(
                name="time_to",
                type=OpenApiTypes.TIME,
                location=OpenApiParameter.QUERY,
                description="Filter by time to example time_to=HH:MM:SS",
            ),
            OpenApiParameter(
                name="balance_source",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                enum=Car.BalanceSource.values,
                description=(
                    "Count only operations paid from this one balance source: "
                    "car, branch or company. Cash requests are not affected."
                ),
            ),
        ],
        responses={
            200: OpenApiResponse(
                description="Success",
                examples=[
                    OpenApiExample(
                        "Example response",
                        value={
                            "cash_request_balance": 100,
                            "operations": [
                                {
                                    "service": 1,
                                    "service_name": "بنزين 92",
                                    "total_balance": 100,
                                    "count": 1,
                                    "amount": 100,
                                    "unit": "لتر",
                                }
                            ],
                        },
                    )
                ],
            )
        },
    )
    def get(self, request):
        station_branch_filter = Q()
        if request.user.role == User.UserRoles.StationOwner:
            station_branch_filter = Q(station_branch__station_id=request.station_id)
            cash_request_filter = station_branch_filter
        if request.user.role == User.UserRoles.StationBranchManager:
            station_branch_filter = Q(station_branch__managers__user=request.user)
            cash_request_filter = station_branch_filter
        if request.user.role == User.UserRoles.StationWorker:
            station_branch_filter = Q(worker=request.user)
            cash_request_filter = Q(approved_by_id=request.user.id)

        today = date.today()
        date_from = request.query_params.get("date_from", today)
        date_to = request.query_params.get("date_to", None)
        time_from = request.query_params.get("time_from", "00:00:00")
        time_to = request.query_params.get("time_to", "23:59:59")
        if date_from:
            station_branch_filter &= Q(modified__date__gte=date_from)
            cash_request_filter &= Q(modified__date__gte=date_from)
        if date_to:
            station_branch_filter &= Q(modified__date__lte=date_to)
            cash_request_filter &= Q(modified__date__lte=date_to)
        if time_from:
            station_branch_filter &= Q(modified__time__gte=time_from)
            cash_request_filter &= Q(modified__time__gte=time_from)
        if time_to:
            station_branch_filter &= Q(modified__time__lte=time_to)
            cash_request_filter &= Q(modified__time__lte=time_to)

        operation_filter = station_branch_filter
        balance_source = balance_source_value(
            request.query_params.get("balance_source")
        )
        if balance_source:
            operation_filter &= Q(balance_source=balance_source)

        operations = (
            CarOperation.objects.filter(
                operation_filter, status=CarOperation.OperationStatus.COMPLETED
            )
            .select_related("service")
            .values("service")
            .annotate(
                total_balance=Sum("station_cost"),
                count=Count("id"),
                amount=Sum("amount"),
                service_name=F("service__name"),
                unit=F("service__unit"),
            )
            .order_by("-total_balance")
        )
        operations = ListStationReportsSerializer(operations, many=True).data

        cash_request_balance = (
            CompanyCashRequest.objects.filter(
                cash_request_filter,
                status=CompanyCashRequest.Status.APPROVED,
            ).aggregate(total_balance=Sum("amount"))["total_balance"]
            or 0
        )

        response_data = {
            "station_id": request.station_id,
            "cash_request_balance": cash_request_balance,
            "operations": operations,
        }
        return Response(response_data)
