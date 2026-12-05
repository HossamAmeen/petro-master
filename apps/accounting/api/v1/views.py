from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import viewsets
from rest_framework.filters import SearchFilter
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated

from apps.accounting.api.v1.filters import (
    CompanyKhaznaTransactionFilter,
    StationKhaznaTransactionFilter,
)
from apps.accounting.api.v1.serializers.company_transaction_serializer import (
    CreateCompanyKhaznaTransactionSerializer,
    CreateStationKhaznaTransactionSerializer,
    KhaznaTransactionSerializer,
    ListCompanyKhaznaTransactionForDashboardSerializer,
    ListCompanyKhaznaTransactionSerializer,
    ListStationKhaznaTransactionSerializer,
    UpdateCompanyKhaznaTransactionSerializer,
    UpdateStationKhaznaTransactionSerializer,
)
from apps.accounting.models import (
    CompanyKhaznaTransaction,
    KhaznaTransaction,
    StationKhaznaTransaction,
)
from apps.shared.constants import COMPANY_ROLES, DASHBOARD_ROLES
from apps.shared.mixins.inject_user_mixins import InjectUserMixin
from apps.shared.permissions import (
    CompanyPermission,
    CustomerSupportReadOnlyPermission,
    DashboardPermission,
    EitherPermission,
    KhaznaTransactionWritePermission,
    StationPermission,
)
from apps.users.models import User


class KhaznaTransactionViewSet(viewsets.ModelViewSet):
    queryset = KhaznaTransaction.objects.order_by("-id")
    serializer_class = KhaznaTransactionSerializer
    permission_classes = [IsAuthenticated, CustomerSupportReadOnlyPermission]

    def get_queryset(self):
        if self.request.user.role == User.UserRoles.CompanyOwner:
            return self.queryset.filter(company=self.request.company_id)
        if self.request.user.role == User.UserRoles.CompanyBranchManager:
            return self.queryset.filter(company=self.request.company_id)
        return self.queryset


class CompanyKhaznaTransactionViewSet(InjectUserMixin, viewsets.ModelViewSet):
    queryset = CompanyKhaznaTransaction.objects.select_related(
        "company", "company_branch", "created_by", "updated_by"
    ).order_by("-id")
    serializer_class = ListCompanyKhaznaTransactionSerializer
    filter_backends = [DjangoFilterBackend, SearchFilter]
    search_fields = ["company__name"]
    filterset_class = CompanyKhaznaTransactionFilter

    def get_permissions(self):
        # Company users only read: a transaction moves balance when it is
        # created or approved, so only the dashboard writes.
        allowed = [DashboardPermission]
        if self.request.method in SAFE_METHODS:
            allowed.append(CompanyPermission)
        return [
            IsAuthenticated(),
            EitherPermission(allowed),
            KhaznaTransactionWritePermission(),
        ]

    def get_serializer_class(self):
        if self.action in ["list", "retrieve"]:
            if self.request.user.role in COMPANY_ROLES:
                return ListCompanyKhaznaTransactionSerializer
            # Permissions allow only company/dashboard roles.
            if self.request.user.role in DASHBOARD_ROLES:  # pragma: no branch
                return ListCompanyKhaznaTransactionForDashboardSerializer
        if self.action == "partial_update":
            return UpdateCompanyKhaznaTransactionSerializer
        if self.action == "create":
            return CreateCompanyKhaznaTransactionSerializer
        return ListCompanyKhaznaTransactionSerializer

    def get_queryset(self):
        if self.request.user.role == User.UserRoles.CompanyOwner:
            return self.queryset.filter(company=self.request.company_id)
        if self.request.user.role == User.UserRoles.CompanyBranchManager:
            return self.queryset.filter(
                company_branch__managers__user_id=self.request.user.id
            )
        return self.queryset


class StationKhaznaTransactionViewSet(InjectUserMixin, viewsets.ModelViewSet):
    queryset = StationKhaznaTransaction.objects.select_related(
        "station", "station_branch", "created_by", "updated_by"
    ).order_by("-id")
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = StationKhaznaTransactionFilter
    search_fields = ["station__name"]
    filter_fields = [
        "station",
        "station_branch",
        "is_incoming",
        "method",
        "is_internal",
    ]
    serializer_class = ListStationKhaznaTransactionSerializer

    def get_serializer_class(self):
        if self.action in ["list", "retrieve"]:
            return ListStationKhaznaTransactionSerializer
        if self.action == "partial_update":
            return UpdateStationKhaznaTransactionSerializer
        if self.action == "create":
            return CreateStationKhaznaTransactionSerializer
        return ListStationKhaznaTransactionSerializer

    def get_permissions(self):
        # Station users only read: a transaction moves balance when it is
        # created or approved, so only the dashboard writes.
        allowed = [DashboardPermission]
        if self.request.method in SAFE_METHODS:
            allowed.append(StationPermission)
        return [
            IsAuthenticated(),
            EitherPermission(allowed),
            KhaznaTransactionWritePermission(),
        ]

    def get_queryset(self):
        if self.request.user.role == User.UserRoles.StationOwner:
            return self.queryset.filter(station_id=self.request.station_id)
        if self.request.user.role == User.UserRoles.StationBranchManager:
            return self.queryset.filter(
                station__branches__managers__user=self.request.user
            )
        if self.request.user.role == User.UserRoles.StationWorker:
            return self.queryset.filter(created_by_id=self.request.user.id)
        return self.queryset
