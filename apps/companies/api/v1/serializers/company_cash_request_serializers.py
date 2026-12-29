from rest_framework import serializers

from apps.companies.api.v1.serializers.company_serializer import CompanyNameSerializer
from apps.companies.api.v1.serializers.driver_serializer import SingleDriverSerializer
from apps.companies.models.company_cash_models import CompanyCashRequest
from apps.companies.models.company_models import Company, Driver
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.constants import COMPANY_ROLES, STATION_ROLES
from apps.stations.api.v1.serializers import StationBranchWithDistrictSerializer
from apps.users.models import User
from apps.users.v1.serializers.user_serializers import SingleUserSerializer


class ListCompanyCashRequestSerializer(serializers.ModelSerializer):
    driver = SingleDriverSerializer()
    is_owner = serializers.SerializerMethodField()
    station_branch = StationBranchWithDistrictSerializer()
    approved_by = SingleUserSerializer()
    created_by = SingleUserSerializer()
    company = CompanyNameSerializer()

    class Meta:
        model = CompanyCashRequest
        fields = [
            "id",
            "code",
            "otp",
            "driver",
            "amount",
            "company_cost",
            "station_cost",
            "status",
            "company",
            "created",
            "modified",
            "is_owner",
            "station_branch",
            "approved_by",
            "created_by",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.request = self.context["request"]
        self.user_role = self.request.user.role

    def get_is_owner(self, obj):
        if self.user_role == User.UserRoles.CompanyOwner:
            return True
        if self.user_role == User.UserRoles.CompanyBranchManager:
            return obj.created_by == self.request.user
        return False

    def to_representation(self, instance):
        data = super().to_representation(instance)
        data["worker"] = data["approved_by"]
        # A cost is empty until it is calculated (the station one on approval);
        # until then `amount` stays the requested cash.
        if self.user_role in COMPANY_ROLES:
            if instance.company_cost is not None:
                data["amount"] = str(instance.company_cost)
        elif self.user_role in STATION_ROLES:
            if instance.station_cost is not None:
                data["amount"] = str(instance.station_cost)
            # The OTP is the driver's proof; the approving worker must not see it.
            data.pop("otp", None)
        return data


class CompanyCashRequestSerializer(serializers.ModelSerializer):
    driver = serializers.PrimaryKeyRelatedField(
        queryset=Driver.objects.none(),
        error_messages={
            "does_not_exist": "هذا السائق غير موجود",
            "incorrect_type": "Invalid type. Expected a driver ID.",
        },
    )

    class Meta:
        model = CompanyCashRequest
        fields = ["driver", "amount"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        request = self.context.get("request")

        queryset = Driver.objects.order_by("-id")
        # Views always pass the request in context.
        if request:  # pragma: no branch
            if request.user.role == User.UserRoles.CompanyOwner:
                queryset = queryset.filter(branch__company_id=request.company_id)
            if request.user.role == User.UserRoles.CompanyBranchManager:
                queryset = queryset.filter(branch__managers__user=request.user)

        self.fields["driver"].queryset = queryset

    def validate(self, attrs):
        request = self.context["request"]
        if request.user.role == User.UserRoles.CompanyOwner:
            parent_balance = (
                Company.objects.filter(id=request.company_id).first().balance
            )
        else:
            driver = Driver.objects.filter(id=request.data["driver"]).first()
            parent_balance = driver.branch.balance
        if attrs["amount"] > parent_balance:
            raise CustomValidationError({"amount": "الرصيد غير كافي"})
        return attrs


class CompanyCashRequestUpdateSerializer(serializers.ModelSerializer):
    otp = serializers.CharField()

    class Meta:
        model = CompanyCashRequest
        fields = ["otp"]

    def validate(self, attrs):
        instance = self.instance
        if instance.status != CompanyCashRequest.Status.IN_PROGRESS:
            raise CustomValidationError({"status": "الطلب غير قابل للتعديل"})
        if instance.otp != attrs["otp"]:
            raise CustomValidationError({"otp": "الكود غير صحيح"})
        return attrs
