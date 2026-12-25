import os

from django.http import FileResponse, Http404
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    OpenApiTypes,
    extend_schema,
)
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import SearchFilter
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.companies.api.v1.filters import CarOperationFilter
from apps.companies.api.v1.serializers.car_operation_serializer import (
    CreateCarOperationSerializer,
    ListCarOperationSerializer,
    ListCompanyCarOperationSerializer,
    SingleCarOperationSerializer,
    UpdateCarOperationSerializer,
)
from apps.companies.helper import (
    balance_source_value,
    export_car_operations,
    export_path,
    get_car_operations_data,
)
from apps.companies.models.company_models import Car, CompanyBranch
from apps.companies.models.operation_model import CarOperation
from apps.notifications.models import Notification
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.constants import COMPANY_ROLES, DASHBOARD_ROLES
from apps.shared.mixins.inject_user_mixins import InjectUserMixin
from apps.shared.permissions import (
    CompanyPermission,
    CustomerSupportReadOnlyPermission,
    DashboardPermission,
    EitherPermission,
    StationPermission,
)
from apps.stations.models.service_models import Service
from apps.users.models import User


class CarOperationViewSet(InjectUserMixin, viewsets.ModelViewSet):
    queryset = CarOperation.objects.select_related(
        "car__branch__company",
        "driver",
        "station_branch",
        "worker__station_branch__district__city",
        "service",
        "created_by",
        "updated_by",
    ).order_by("-id")
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = CarOperationFilter
    serializer_class = ListCarOperationSerializer
    search_fields = [
        "code",
        "car__code",
        "driver__name",
        "station_branch__name",
        "worker__name",
    ]

    def get_permissions(self):
        if self.action in ["export", "download_excel"]:
            return [IsAuthenticated(), CompanyPermission()]
        if self.action == "create":
            return [
                IsAuthenticated(),
                DashboardPermission(),
                CustomerSupportReadOnlyPermission(),
            ]
        if self.action in ["list", "retrieve", "partial_update"]:
            return [
                IsAuthenticated(),
                EitherPermission(
                    [CompanyPermission, DashboardPermission, StationPermission]
                ),
                CustomerSupportReadOnlyPermission(),
            ]
        return [*super().get_permissions(), CustomerSupportReadOnlyPermission()]

    def get_serializer_class(self):
        if self.action == "list":
            if self.request.user.role in COMPANY_ROLES:
                return ListCompanyCarOperationSerializer
            elif self.request.user.role in DASHBOARD_ROLES:
                return ListCarOperationSerializer
        if self.action == "retrieve":
            return SingleCarOperationSerializer
        if self.action == "create":
            return CreateCarOperationSerializer
        if self.action == "partial_update":
            return UpdateCarOperationSerializer
        return ListCarOperationSerializer

    def get_queryset(self):
        if self.request.user.role == User.UserRoles.CompanyOwner:
            return self.queryset.filter(
                car__branch__company=self.request.company_id,
                service__type__in=[
                    Service.ServiceType.PETROL,
                    Service.ServiceType.DIESEL,
                ],
            )
        if self.request.user.role == User.UserRoles.CompanyBranchManager:
            return self.queryset.filter(
                car__branch__managers__user=self.request.user,
                service__type__in=[
                    Service.ServiceType.PETROL,
                    Service.ServiceType.DIESEL,
                ],
            )
        return self.queryset.distinct()

    def destroy(self, request, *args, **kwargs):
        raise CustomValidationError("disallowed delete method")

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="car",
                type=OpenApiTypes.INT,
                location=OpenApiParameter.QUERY,
                description="Filter by car code",
            ),
            OpenApiParameter(
                name="date_from",
                type=OpenApiTypes.DATE,
                location=OpenApiParameter.QUERY,
                description="Filter operations from this date (YYYY-MM-DD)",
            ),
            OpenApiParameter(
                name="date_to",
                type=OpenApiTypes.DATE,
                location=OpenApiParameter.QUERY,
                description="Filter operations to this date (YYYY-MM-DD)",
            ),
            OpenApiParameter(
                name="balance_source",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                enum=Car.BalanceSource.values,
                description="Filter by the one balance that paid: car, branch or company",
            ),
        ],
        responses={
            200: OpenApiResponse(
                response={
                    "type": "object",
                    "properties": {
                        "message": {"type": "string"},
                        "download_url": {"type": "string"},
                    },
                },
                description="Current car balance after the update.",
            )
        },
    )
    @action(detail=False, methods=["get"], url_path="export")
    def export(self, request, *args, **kwargs):
        date_from = request.query_params.get("date_from")
        date_to = request.query_params.get("date_to")
        if not date_from and not date_to:
            raise CustomValidationError(
                message="يجب تحديد تاريخ البداية أو تاريخ النهاية على الأقل للاستخراج",
                code="date_range_required",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

        branches = []
        if request.user.role == User.UserRoles.CompanyOwner:
            branches = CompanyBranch.objects.filter(company_id=request.company_id)
        # CompanyPermission allows only these roles.
        elif (
            request.user.role == User.UserRoles.CompanyBranchManager
        ):  # pragma: no branch
            branches = CompanyBranch.objects.filter(
                managers__user=request.user, company_id=request.company_id
            )
        branches = branches.values_list("id", flat=True)
        branches = set(branches)
        balance_source = balance_source_value(
            request.query_params.get("balance_source")
        )
        queryset = get_car_operations_data(
            company_id=request.company_id,
            branches=branches,
            car=request.query_params.get("car"),
            balance_source=balance_source,
            date_from=date_from,
            date_to=date_to,
        )

        error_message = "لا توجد بيانات للاستخراج"
        if date_from:
            error_message = "لا توجد بيانات للاستخراج من تاريخ {}".format(date_from)
        if date_to:
            error_message = "لا توجد بيانات للاستخراج ل {}".format(date_to)

        if not queryset:
            raise CustomValidationError(
                message=error_message, status_code=status.HTTP_400_BAD_REQUEST
            )

        filename = export_car_operations(
            user_id=request.user.id,
            company_id=request.company_id,
            branches=branches,
            car=request.query_params.get("car"),
            balance_source=balance_source,
            date_from=date_from,
            date_to=date_to,
        )

        # Create download URL
        base_url = request.build_absolute_uri("/")[:-1]
        download_url = f"{base_url}/api/v1/companies/car-operations/download-excel/?file={filename}"

        Notification.objects.create(
            user=request.user,
            title="يتم الان استخراج العمليات",
            description="يتم الان استخراج العمليات وسوف يتم ارسال اليك اشعار لك لتحميل الملف بعد الانتهاء",
            type=Notification.NotificationType.GENERAL,
            url=download_url,  # Store the download URL
        )

        # Return both message and download URL
        return Response(
            {
                "message": "يتم الان استخراج العمليات وسوف يتم ارسال اليك اشعار لك لتحميل الملف بعد الانتهاء",
                "download_url": download_url,
                "query_param": {
                    "car": request.query_params.get("car"),
                    "balance_source": balance_source,
                    "date_from": date_from,
                    "date_to": date_to,
                },
            }
        )

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="file",
                type=OpenApiTypes.STR,
                location=OpenApiParameter.QUERY,
                description="Filename to download",
                required=True,
            )
        ],
        responses={200: OpenApiTypes.BINARY, 404: OpenApiTypes.OBJECT},
        description="Download Excel file by filename",
    )
    @action(detail=False, methods=["get"], url_path="download-excel")
    def download_excel(self, request):
        filename = request.GET.get("file")
        if not filename:
            raise Http404("File not specified")

        # Only an export this user made, by its exact name: any other name,
        # including one with "../" or an absolute path, is not found.
        filepath = export_path(request.user.id, filename)
        if not filepath or not os.path.isfile(filepath):
            raise Http404("File not found")

        response = FileResponse(open(filepath, "rb"))
        response["Content-Disposition"] = f'attachment; filename="{filename}"'  # noqa
        return response
