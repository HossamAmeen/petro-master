from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiExample,
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
)
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.filters import SearchFilter
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView, Response, status

from apps.accounting.api.v1.serializers.company_transaction_serializer import (
    ListCompanyHomeKhaznaTransactionSerializer,
)
from apps.accounting.helpers import generate_company_transaction
from apps.accounting.models import CompanyKhaznaTransaction
from apps.companies.api.v1.filters import CompanyBranchFilter, CompanyFilter
from apps.companies.api.v1.serializers.branch_serializers import (
    BranchBalanceUpdateSerializer,
    CompanyBranchAssignManagersSerializer,
    CompanyBranchCreationSerializer,
    CompanyBranchSerializer,
    ListCompanyBranchNameSerializer,
    ListCompanyBranchSerializer,
    RetrieveCompanyBranchSerializer,
)
from apps.companies.api.v1.serializers.car_operation_serializer import (
    ListCompanyHomeCarOperationSerializer,
)
from apps.companies.api.v1.serializers.company_serializer import (
    CompanyCreationSerializer,
    CompanyUpdateSerializer,
    ListCompanyNameSerializer,
    ListCompanySerializer,
)
from apps.companies.balance_check import collect_company_balance_check
from apps.companies.models.company_cash_models import CompanyCashRequest
from apps.companies.models.company_models import Car, Company, CompanyBranch
from apps.companies.models.operation_model import CarOperation
from apps.notifications.models import Notification
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.constants import COMPANY_ROLES
from apps.shared.locks import lock_rows
from apps.shared.mixins.inject_user_mixins import InjectUserMixin
from apps.shared.permissions import (
    CompanyOrDashboardPermission,
    CompanyOwnerPermission,
    CompanyPermission,
    CustomerSupportReadOnlyPermission,
    DashboardPermission,
    EitherPermission,
)
from apps.users.models import CompanyBranchManager, User


class CompanyViewSet(InjectUserMixin, viewsets.ModelViewSet):
    queryset = (
        Company.objects.select_related("district")
        .annotate(
            total_branches=Count("branches", distinct=True),
            total_cars=Count("branches__cars", distinct=True),
            total_drivers=Count("branches__drivers", distinct=True),
            total_managers=Count("branches__managers", distinct=True),
        )
        .order_by("-id")
    )
    permission_classes = [
        IsAuthenticated,
        CompanyOrDashboardPermission,
        CustomerSupportReadOnlyPermission,
    ]

    def get_serializer_class(self):
        if self.request.method == "GET":
            if self.request.query_params.get("no_paginate", "").lower() == "true":
                return ListCompanyNameSerializer
            return ListCompanySerializer
        if self.request.method == "POST":
            return CompanyCreationSerializer
        return CompanyUpdateSerializer

    filterset_class = CompanyFilter
    search_fields = ["name", "phone_number"]

    def perform_destroy(self, instance):
        if CarOperation.objects.filter(car__branch__company=instance).exists():
            raise CustomValidationError(
                message="لا يمكن حذف الشركة لوجود عمليات مرتبطة بها",
                code="has_operations",
            )
        instance.delete()

    @extend_schema(
        responses={
            200: OpenApiResponse(
                response=OpenApiTypes.OBJECT,
                description=(
                    "Every money movement of the company (khazna transactions, "
                    "car operations and driver cash requests) with the balances "
                    "held by the company, its branches and its cars, and the "
                    "difference between the two."
                ),
            )
        },
        examples=[
            OpenApiExample(
                "Balance check",
                value={
                    "company": {"id": 1, "name": "Company", "is_active": True},
                    "balances": {
                        "company_balance": "100.00",
                        "branches_balance": "80.00",
                        "cars_balance": "20.00",
                        "total_balance": "200.00",
                        "branches_count": 2,
                        "cars_count": 5,
                    },
                    "transactions": {
                        "count": 4,
                        "deposits": "1000.00",
                        "withdrawals": "100.00",
                        "net_deposits": "900.00",
                    },
                    "operations": {"count": 3, "total_company_cost": "700.00"},
                    "cash_requests": {"count": 1, "spent_company_cost": "0.00"},
                    "reconciliation": {
                        "expected_balance": "200.00",
                        "actual_balance": "200.00",
                        "difference": "0.00",
                        "is_balanced": True,
                    },
                    "branches": [],
                },
                response_only=True,
            )
        ],
    )
    @action(
        detail=True,
        methods=["get"],
        url_path="balance-check",
        url_name="balance-check",
    )
    def balance_check(self, request, *args, **kwargs):
        company = self.get_object()
        if request.user.role in COMPANY_ROLES and company.id != request.company_id:
            raise CustomValidationError(
                message="لا يمكنك الاطلاع على رصيد شركة أخرى",
                code="forbidden_company",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        return Response(collect_company_balance_check(company))


class CompanyBranchViewSet(InjectUserMixin, viewsets.ModelViewSet):
    queryset = CompanyBranch.objects.order_by("-id")
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_class = CompanyBranchFilter
    search_fields = ["name", "address", "company__name", "district__name"]

    def get_permissions(self):
        if self.action == "list":
            return [
                IsAuthenticated(),
                EitherPermission([CompanyPermission, DashboardPermission]),
            ]
        if self.action == "assign_managers":
            return [IsAuthenticated(), CompanyOwnerPermission()]
        if self.action == "update_balance":
            return [IsAuthenticated(), CompanyOwnerPermission()]
        if self.action == "create":
            return [
                IsAuthenticated(),
                DashboardPermission(),
                CustomerSupportReadOnlyPermission(),
            ]
        return [*super().get_permissions(), CustomerSupportReadOnlyPermission()]

    def get_queryset(self):
        if self.request.query_params.get("no_paginate", "").lower() != "true":
            self.queryset = (
                self.queryset.select_related(
                    "district__city", "company", "created_by", "updated_by"
                )
                .prefetch_related("managers")
                .annotate(
                    cars_count=Count("cars", distinct=True),
                    drivers_count=Count("drivers", distinct=True),
                    managers_count=Count("managers", distinct=True),
                )
            )
        if self.request.user.role == User.UserRoles.CompanyOwner:
            self.queryset = self.queryset.filter(company=self.request.company_id)
        if self.request.user.role == User.UserRoles.CompanyBranchManager:
            self.queryset = self.queryset.filter(managers__user=self.request.user)
        return self.queryset.distinct()

    def get_serializer_class(self):
        if self.action == "create":
            return CompanyBranchCreationSerializer
        if self.action == "list":
            if self.request.query_params.get("no_paginate", "").lower() == "true":
                return ListCompanyBranchNameSerializer
            return ListCompanyBranchSerializer
        if self.action == "retrieve":
            return RetrieveCompanyBranchSerializer
        if self.action == "assign_managers":
            # Assign_managers builds its serializer directly.
            return CompanyBranchAssignManagersSerializer  # pragma: no cover
        if self.action == "update_balance":
            return BranchBalanceUpdateSerializer
        return CompanyBranchSerializer

    @extend_schema(
        parameters=[
            OpenApiParameter(
                name="no_paginate",
                type=OpenApiTypes.BOOL,
                description="if true will return all data without pagination",
            )
        ],
        responses={
            200: OpenApiResponse(
                response=ListCompanyBranchSerializer(many=True),
                description="List of company branches.",
            )
        },
    )
    def list(self, request, *args, **kwargs):
        return super().list(request, *args, **kwargs)

    @action(detail=True, methods=["post"], url_name="assign-managers")
    def assign_managers(self, request, *args, **kwargs):
        """
        Assign multiple managers to a branch
        Expects: {'managers': [list_of_user_ids]}
        """
        branch = self.get_object()

        serializer = CompanyBranchAssignManagersSerializer(
            data=request.data, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        managers = set(serializer.validated_data.get("managers", []))
        # Atomic transaction for data consistency
        with transaction.atomic():
            # Clear existing managers
            branch.managers.all().delete()

            # Create new assignments
            CompanyBranchManager.objects.bulk_create(
                [
                    CompanyBranchManager(
                        user_id=user_id,
                        company_branch=branch,
                        created_by=request.user,
                        updated_by=request.user,
                    )
                    for user_id in managers
                ]
            )

        return Response(
            {"message": "تم تعيين المديرين بنجاح"}, status=status.HTTP_200_OK
        )

    @extend_schema(
        request=BranchBalanceUpdateSerializer,
        responses={
            200: OpenApiResponse(
                response={
                    "type": "object",
                    "properties": {
                        "balance": {"type": "number", "format": "decimal"},
                    },
                    "required": ["balance"],
                },
                description="Current branch balance after the update.",
            )
        },
        examples=[
            OpenApiExample(
                "Add Balance Example",
                value={"amount": "100.00", "type": "add"},
                request_only=True,
            ),
            OpenApiExample(
                "Pull Balance Example",
                value={"amount": "50.00", "type": "subtract"},
                request_only=True,
            ),
        ],
    )
    @action(
        detail=True,
        methods=["post"],
        url_path="update-balance",
        url_name="update_balance",
    )
    def update_balance(self, request, *args, **kwargs):
        company_branch = self.get_object()
        company = company_branch.company
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            # Both balances are read, checked and written back: lock them
            # (company first, as every money path does) and read them fresh.
            lock_rows(Company, company.pk)
            lock_rows(CompanyBranch, company_branch.pk)
            company.refresh_from_db()
            company_branch.refresh_from_db()
            if serializer.validated_data["type"] == "add":
                company.refresh_from_db()
                if company.balance >= serializer.validated_data["amount"]:
                    company.balance -= serializer.validated_data["amount"]
                    company.save()
                    company_branch.refresh_from_db()
                    company_branch.balance += serializer.validated_data["amount"]
                    company_branch.save()
                    message = f"تم شحن رصيد فرع {company_branch.name} برصيد {serializer.validated_data['amount']}"
                    generate_company_transaction(
                        company_id=self.request.company_id,
                        company_branch_id=company_branch.id,
                        amount=serializer.validated_data["amount"],
                        status=CompanyKhaznaTransaction.TransactionStatus.APPROVED,
                        description=message,
                        is_internal=True,
                        for_what=CompanyKhaznaTransaction.ForWhat.CAR,
                        created_by_id=request.user.id,
                        balance_holder=company_branch,
                    )
                    notification_users = list(
                        company_branch.managers.values_list("user_id", flat=True)
                    )
                    notification_users.append(request.user.id)
                    for user_id in notification_users:
                        Notification.objects.create(
                            user_id=user_id,
                            title=message,
                            description=message,
                            type=Notification.NotificationType.MONEY,
                        )
                else:
                    raise CustomValidationError(
                        message="الشركة لا تمتلك كافٍ من المال",
                        code="not_enough_balance",
                        errors=[],
                        status_code=status.HTTP_400_BAD_REQUEST,
                    )
            # Type is a ChoiceField.
            elif serializer.validated_data["type"] == "subtract":  # pragma: no branch
                company_branch.refresh_from_db()
                if company_branch.balance >= serializer.validated_data["amount"]:
                    company_branch.balance -= serializer.validated_data["amount"]
                    company_branch.save()
                    company.refresh_from_db()
                    company.balance += serializer.validated_data["amount"]
                    company.save()
                    notification_users = list(
                        company_branch.managers.values_list("user_id", flat=True)
                    )
                    notification_users.append(request.user.id)
                    message = f"تم خصم مبلغ {serializer.validated_data['amount']} من رصيد فرع {company_branch.name}"
                    generate_company_transaction(
                        company_id=self.request.company_id,
                        company_branch_id=company_branch.id,
                        amount=serializer.validated_data["amount"],
                        status=CompanyKhaznaTransaction.TransactionStatus.APPROVED,
                        description=message,
                        is_internal=True,
                        for_what=CompanyKhaznaTransaction.ForWhat.CAR,
                        created_by_id=request.user.id,
                        balance_holder=company_branch,
                    )
                    for user_id in notification_users:
                        Notification.objects.create(
                            user_id=user_id,
                            title=message,
                            description=message,
                            type=Notification.NotificationType.MONEY,
                        )
                else:
                    raise CustomValidationError(
                        message="الفرع لا تمتلك كافٍ من المال",
                        code="not_enough_balance",
                        errors=[],
                        status_code=status.HTTP_400_BAD_REQUEST,
                    )

        return Response({"balance": company_branch.balance}, status=status.HTTP_200_OK)


class CompanyHomeView(APIView):
    permission_classes = [IsAuthenticated, CompanyPermission]

    def get(self, request, *args, **kwargs):
        if self.request.user.role == User.UserRoles.CompanyOwner:
            branches_id = CompanyBranch.objects.filter(
                company_id=request.company_id
            ).values_list("id", flat=True)
        # CompanyPermission allows only these roles.
        elif (
            self.request.user.role == User.UserRoles.CompanyBranchManager
        ):  # pragma: no branch
            branches_id = CompanyBranch.objects.filter(
                managers__user_id=request.user.id
            ).values_list("id", flat=True)

        branches_filter = Q(branches__id__in=set(branches_id))

        diesel_car_filter = Q(
            branches__cars__fuel_type=Car.FuelType.DIESEL, branches__id__in=branches_id
        )
        gasoline_car_filter = Q(
            branches__cars__fuel_type=Car.FuelType.GASOLINE,
            branches__id__in=branches_id,
        )
        today = timezone.localdate()
        drivers_lincense_expiration_date_filter = Q(
            branches__drivers__lincense_expiration_date__lt=today,
            branches__id__in=branches_id,
        )
        # Still valid, but expiring within the next 30 days.
        drivers_lincense_expiration_date_filter_30_days = Q(
            branches__drivers__lincense_expiration_date__range=(
                today,
                today + timedelta(days=30),
            ),
            branches__id__in=branches_id,
        )

        company = (
            Company.objects.filter(id=request.company_id)
            .annotate(
                total_cars_count=Count(
                    "branches__cars", distinct=True, filter=branches_filter
                ),
                diesel_cars_count=Count(
                    "branches__cars", filter=diesel_car_filter, distinct=True
                ),
                gasoline_cars_count=Count(
                    "branches__cars", filter=gasoline_car_filter, distinct=True
                ),
                total_drivers_count=Count(
                    "branches__drivers", distinct=True, filter=branches_filter
                ),
                total_drivers_with_lincense_expiration_date=Count(
                    "branches__drivers",
                    filter=drivers_lincense_expiration_date_filter,
                    distinct=True,
                ),
                total_drivers_with_lincense_expiration_date_30_days=Count(
                    "branches__drivers",
                    filter=drivers_lincense_expiration_date_filter_30_days,
                    distinct=True,
                ),
                total_branches_count=Count(
                    "branches", distinct=True, filter=branches_filter
                ),
            )
            .first()
        )
        if not company:
            return Response(
                {"message": "Company not found"}, status=status.HTTP_404_NOT_FOUND
            )
        cash_requests_balance = (
            CompanyCashRequest.objects.filter(
                driver__branch__in=branches_id,
                status=CompanyCashRequest.Status.IN_PROGRESS,
            ).aggregate(Sum("amount"))["amount__sum"]
            or 0
        )
        # Summed in their own queries: on the joined queryset above every balance
        # repeats once per joined row, and Sum(distinct=True) is no way out since
        # it drops cars or branches that happen to hold equal balances.
        cars_balance = (
            Car.objects.filter(
                branch__company_id=company.id, branch__in=branches_id
            ).aggregate(total=Sum("balance"))["total"]
            or 0
        )
        branches_balance = (
            CompanyBranch.objects.filter(
                company_id=company.id, id__in=branches_id
            ).aggregate(total=Sum("balance"))["total"]
            or 0
        )

        if self.request.user.role == User.UserRoles.CompanyOwner:
            base_balance = company.balance if company.balance else 0
            total_balance = (
                company.balance
                + cars_balance
                + branches_balance
                + cash_requests_balance
            )
        # CompanyPermission allows only these roles.
        elif (
            self.request.user.role == User.UserRoles.CompanyBranchManager
        ):  # pragma: no branch
            base_balance = branches_balance
            total_balance = base_balance + cars_balance + cash_requests_balance

        response_data = {
            "name": company.name,
            "total_cars_count": company.total_cars_count,
            "diesel_cars_count": company.diesel_cars_count,
            "gasoline_cars_count": company.gasoline_cars_count,
            "total_drivers_count": company.total_drivers_count,
            "total_drivers_with_lincense_expiration_date": company.total_drivers_with_lincense_expiration_date,
            "total_drivers_with_lincense_expiration_date_30_days": company.total_drivers_with_lincense_expiration_date_30_days,
            "total_branches_count": company.total_branches_count,
            "total_branch_count": company.total_branches_count,
            "balance": base_balance,
            "cars_balance": cars_balance,
            "branches_balance": branches_balance,
            "cash_requests_balance": cash_requests_balance,
            "total_balance": total_balance if total_balance else 0,
        }

        response_data["car_operations"] = ListCompanyHomeCarOperationSerializer(
            CarOperation.objects.filter(car__branch__in=branches_id).order_by("-id")[
                :3
            ],
            many=True,
        ).data
        company_transactions = (
            CompanyKhaznaTransaction.objects.filter(company_branch__in=branches_id)
            .distinct()
            .order_by("-id")[:3]
        )
        transactions_serializer = ListCompanyHomeKhaznaTransactionSerializer(
            company_transactions, many=True
        )
        response_data["company_transactions"] = transactions_serializer.data

        response_data["branches"] = branches_id
        return Response(response_data)
