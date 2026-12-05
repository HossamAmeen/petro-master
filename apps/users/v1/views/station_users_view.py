from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, viewsets
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated

from apps.shared.base_exception_class import CustomValidationError
from apps.shared.constants import STATION_ADMIN_ROLES, STATION_ROLES
from apps.shared.permissions import (
    CustomerSupportReadOnlyPermission,
    DashboardPermission,
    EitherPermission,
    StationBranchManagerPermission,
    StationOwnerPermission,
    StationPermission,
)
from apps.users.models import StationOwner, User, Worker
from apps.users.v1.filters import (
    StationBranchManagerFilter,
    StationOwnerFilter,
    WorkerFilter,
)
from apps.users.v1.serializers.station_serializer import (
    CreateWorkerSerializer,
    ListStationBranchManagerSerializer,
    ListStationOwnerSerializer,
    ListWorkerSerializer,
    StationBranchManagerCreationSerializer,
    StationOwnerSerializer,
    UpdateWorkerSerializer,
)


class StationOwnerViewSet(viewsets.ModelViewSet):
    queryset = (
        StationOwner.objects.select_related("station")
        .filter(role=User.UserRoles.StationOwner)
        .order_by("-id")
    )
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_class = StationOwnerFilter
    search_fields = ["name", "phone_number", "email"]

    def get_permissions(self):
        # Station roles only read their own station's owners. Creating,
        # changing or deleting an owner account is for the dashboard.
        allowed = [DashboardPermission]
        if self.request.method in SAFE_METHODS:
            allowed.append(StationPermission)
        return [
            IsAuthenticated(),
            EitherPermission(allowed),
            CustomerSupportReadOnlyPermission(),
        ]

    def get_queryset(self):
        if self.request.user.role in STATION_ROLES:
            return self.queryset.filter(station=self.request.station_id)
        return self.queryset

    def get_serializer_class(self):
        if self.request.method == "GET":
            return ListStationOwnerSerializer
        return StationOwnerSerializer


class StationBranchManagerViewSet(viewsets.ModelViewSet):
    queryset = (
        StationOwner.objects.filter(role=User.UserRoles.StationBranchManager)
        .select_related("station")
        .order_by("-id")
    )
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_class = StationBranchManagerFilter
    search_fields = ["name", "phone_number", "email"]

    def get_permissions(self):
        # Station owners and branch managers read their station's managers;
        # only the owner and the dashboard create, change or delete them.
        # Workers have no access.
        allowed = [StationOwnerPermission, DashboardPermission]
        if self.request.method in SAFE_METHODS:
            allowed.append(StationBranchManagerPermission)
        return [
            IsAuthenticated(),
            EitherPermission(allowed),
            CustomerSupportReadOnlyPermission(),
        ]

    def get_queryset(self):
        if self.request.user.role in STATION_ADMIN_ROLES:
            return self.queryset.filter(station=self.request.station_id)
        return self.queryset

    def get_serializer_class(self):
        if self.request.method == "GET":
            return ListStationBranchManagerSerializer
        return StationBranchManagerCreationSerializer

    def perform_destroy(self, instance):
        if instance.station_branch_managers.exists():
            raise CustomValidationError(
                message="لا يمكن حذف مدير الفرع لأنه مرتبط بفروع محطة",
                code="protected",
            )
        instance.delete()


class WorkerViewSet(viewsets.ModelViewSet):
    queryset = Worker.objects.select_related("station_branch").order_by("-id")
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_class = WorkerFilter
    search_fields = ["name", "phone_number", "email"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_permissions(self):
        # Workers have no access: owners manage their station's workers and
        # branch managers the workers of the branches they manage.
        return [
            IsAuthenticated(),
            EitherPermission(
                [
                    StationOwnerPermission,
                    StationBranchManagerPermission,
                    DashboardPermission,
                ]
            ),
            CustomerSupportReadOnlyPermission(),
        ]

    def get_serializer_class(self):
        if self.request.method == "POST":
            return CreateWorkerSerializer
        if self.request.method == "PATCH":
            return UpdateWorkerSerializer
        return ListWorkerSerializer

    def get_queryset(self):
        if self.request.user.role == User.UserRoles.StationOwner:
            return self.queryset.filter(
                station_branch__station_id=self.request.station_id
            )
        if self.request.user.role == User.UserRoles.StationBranchManager:
            return self.queryset.filter(
                station_branch__managers__user=self.request.user
            )
        return self.queryset
