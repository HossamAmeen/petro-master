from datetime import timedelta

from django.utils import timezone
from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from apps.companies.api.v1.serializers.branch_serializers import (
    SingleBranchWithDistrictSerializer,
)
from apps.companies.models.company_models import Car, CarCode, CompanyBranch
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.constants import COMPANY_ROLES
from apps.stations.api.v1.serializers import ServiceNameSerializer
from apps.users.models import User
from apps.utilities.serializers import BalanceUpdateSerializer

FUEL_TYPE_CHOICES = {
    Car.FuelType.DIESEL: "ديزل",
    Car.FuelType.SOLAR: "سولار",
    Car.FuelType.GASOLINE: "بنزين",
    Car.FuelType.ELECTRIC: "كهرباء",
    Car.FuelType.NATURAL_GAS: "غاز طبيعي",
}


class ListCarSerializer(serializers.ModelSerializer):
    service = ServiceNameSerializer()
    backup_service = ServiceNameSerializer()
    branch = SingleBranchWithDistrictSerializer()
    is_license_expiring_soon = serializers.SerializerMethodField()
    company_name = serializers.CharField(source="branch.company.name")

    class Meta:
        model = Car
        fields = "__all__"
        read_only_fields = ["created_by", "updated_by"]

    def get_is_license_expiring_soon(self, obj):
        if obj.license_expiration_date:
            expiry_date = obj.license_expiration_date
            time_difference = expiry_date - timezone.localtime().date()
            return time_difference <= timedelta(days=30)
        return False

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["fuel_type"] = FUEL_TYPE_CHOICES.get(data["fuel_type"], data["fuel_type"])
        return data


class CarSerializer(serializers.ModelSerializer):

    class Meta:
        model = Car
        fields = "__all__"
        # The balance moves only through update-balance and operations.
        read_only_fields = ["created_by", "updated_by", "balance"]

    def _is_allowed_branch(self, branch):
        # Company users put cars only in their own company's branches, and a
        # branch manager only in a branch it manages.
        request = self.context["request"]
        if request.user.role not in COMPANY_ROLES:
            return True
        branches = CompanyBranch.objects.filter(
            id=branch.id, company_id=request.company_id
        )
        if request.user.role == User.UserRoles.CompanyBranchManager:
            branches = branches.filter(managers__user=request.user)
        return branches.exists()

    def validate(self, attrs):
        super().validate(attrs)
        if "branch" in attrs and not self._is_allowed_branch(attrs["branch"]):
            raise CustomValidationError(
                message="الفرع غير موجود في الشركة",
                code="invalid",
                errors=[],
            )
        permitted_fuel_amount = attrs.get(
            "permitted_fuel_amount",
            getattr(self.instance, "permitted_fuel_amount", None),
        )
        tank_capacity = attrs.get(
            "tank_capacity", getattr(self.instance, "tank_capacity", None)
        )
        # Both are non-null model fields.
        if (
            permitted_fuel_amount is not None and tank_capacity is not None
        ):  # pragma: no branch
            if permitted_fuel_amount > tank_capacity:
                raise CustomValidationError(
                    message="الكمية المسموح بها أكبر من حجم المخزون",
                    code="invalid",
                    errors=[],
                )
        balance_source = attrs.get("balance_source")
        if (
            balance_source
            and self.instance
            and balance_source != Car.BalanceSource.CAR
            and self.instance.balance > 0
        ):
            raise CustomValidationError(
                message="يجب سحب رصيد السيارة أولا قبل تحويلها للخصم من رصيد الفرع أو الشركة",
                code="invalid",
                errors=[],
            )
        if attrs.get("service") and attrs.get("backup_service"):
            if attrs.get("service") == attrs.get("backup_service"):
                raise CustomValidationError(
                    message="لا يمكن أن يكون الخدمة الرئيسية والنسخة الاحتياطية نفس الخدمة",
                    code="invalid",
                    errors=[],
                )
        if attrs.get("code"):
            if not CarCode.objects.filter(code=attrs["code"]).exists():
                raise CustomValidationError(
                    message="رقم الكود غير موجود في السستم",
                    code="invalid",
                    errors=[],
                )
            existing_car = Car.objects.filter(code=attrs["code"])
            if self.instance:
                existing_car = existing_car.exclude(id=self.instance.id)
            if existing_car.exists():
                # The unique `code` field rejects duplicates first.
                raise CustomValidationError(  # pragma: no cover
                    message="رقم السيارة موجود بالفعل",
                    code="invalid",
                    errors=[],
                )

        return attrs


class CarCreationSerializer(CarSerializer):
    pass


@extend_schema_serializer(
    exclude_fields=["updated_at", "created", "created_by", "updated_by"]
)
class CarUpdateWithCompanySerializer(CarSerializer):
    class Meta:
        model = Car
        exclude = [
            "code",
            "balance",
            "is_blocked_balance_update",
            "created_by",
            "last_meter",
        ]


class CarWithPlateInfoSerializer(serializers.ModelSerializer):
    class Meta:
        model = Car
        fields = ["id", "code", "plate_number", "plate_character", "plate_color"]


class CarBalanceUpdateSerializer(BalanceUpdateSerializer):
    pass


class RetrieveCarWithCompanySerializer(serializers.ModelSerializer):
    company = serializers.CharField(source="branch.company.name")

    class Meta:
        model = Car
        fields = [
            "id",
            "code",
            "plate_number",
            "plate_character",
            "plate_color",
            "company",
        ]

    def to_representation(self, instance):
        data = super().to_representation(instance)
        return data
