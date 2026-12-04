from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, viewsets
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated

from apps.shared.constants import COMPANY_ROLES
from apps.shared.mixins.inject_user_mixins import InjectUserMixin
from apps.shared.permissions import (
    CompanyOwnerPermission,
    CompanyPermission,
    CustomerSupportReadOnlyPermission,
    DashboardPermission,
    EitherPermission,
)
from apps.users.models import CompanyUser, User
from apps.users.v1.filters import CompanyBranchManagerFilter, CompanyOwnerFilter
from apps.users.v1.serializers.company_user_serializer import (
    CompanyBranchManagerSerializer,
    CreateCompanyOwnerSerializer,
    ListCompanyBranchManagerSerializer,
    ListCompanyOwnerSerializer,
    RetrieveCompanyBranchManagerSerializer,
)


class CompanyOwnerViewSet(viewsets.ModelViewSet):
    queryset = (
        CompanyUser.objects.filter(role=User.UserRoles.CompanyOwner)
        .select_related("company", "created_by", "updated_by")
        .order_by("-id")
    )
    search_fields = ["name", "phone_number", "email"]
    filter_backends = [DjangoFilterBackend, filters.SearchFilter]
    filterset_class = CompanyOwnerFilter

    def get_serializer_class(self):
        if self.request.method == "GET":
            return ListCompanyOwnerSerializer
        return CreateCompanyOwnerSerializer

    def get_permissions(self):
        return [
            IsAuthenticated(),
            EitherPermission([DashboardPermission]),
            CustomerSupportReadOnlyPermission(),
        ]


class CompanyBranchManagerViewSet(InjectUserMixin, viewsets.ModelViewSet):
    filterset_class = CompanyBranchManagerFilter
    queryset = (
        CompanyUser.objects.filter(role=User.UserRoles.CompanyBranchManager)
        .select_related("company", "created_by", "updated_by")
        .order_by("-id")
    )
    search_fields = ["name", "phone_number", "email"]

    def get_queryset(self):
        if self.request.user.role in COMPANY_ROLES:
            self.queryset = self.queryset.filter(company=self.request.company_id)
        if self.action == "retrieve":
            self.queryset = self.queryset.prefetch_related("company_branch_managers")
        return self.queryset.distinct()

    def get_serializer_class(self):
        if self.action == "list":
            return ListCompanyBranchManagerSerializer
        if self.action == "retrieve":
            return RetrieveCompanyBranchManagerSerializer
        return CompanyBranchManagerSerializer

    def get_permissions(self):
        # Company users read their own company's managers. Only the company
        # owner and the dashboard create, change or delete them.
        if self.request.method in SAFE_METHODS:
            allowed = [CompanyPermission, DashboardPermission]
        else:
            allowed = [CompanyOwnerPermission, DashboardPermission]
        return [
            IsAuthenticated(),
            EitherPermission(allowed),
            CustomerSupportReadOnlyPermission(),
        ]
