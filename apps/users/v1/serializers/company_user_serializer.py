from django.contrib.auth.hashers import make_password
from rest_framework import serializers

from apps.companies.api.v1.serializers.company_serializer import CompanyNameSerializer
from apps.companies.models.company_models import Company, CompanyBranch
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.constants import COMPANY_ROLES, DASHBOARD_ROLES
from apps.users.models import CompanyBranchManager, CompanyUser, User

from .user_serializers import SingleUserSerializer


class CreateCompanyOwnerSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(required=False)
    password = serializers.CharField(required=True, write_only=True)
    company_branches = serializers.ListField(
        child=serializers.IntegerField(), required=False
    )
    company_id = serializers.IntegerField(required=False)

    class Meta:
        model = CompanyUser
        fields = [
            "id",
            "name",
            "email",
            "phone_number",
            "role",
            "password",
            "company_id",
            "company_branches",
        ]

    def validate(self, attrs):
        if self.context["request"].user.role in DASHBOARD_ROLES:
            if "company_id" not in attrs:
                raise CustomValidationError("لازم اختيار الشركة")

            if "company_branches" in attrs:
                self.company_branches = CompanyBranch.objects.filter(
                    id__in=attrs["company_branches"], company_id=attrs["company_id"]
                )
                if self.company_branches.count() != len(attrs["company_branches"]):
                    raise CustomValidationError("بعض الفروع غير موجودة في المحطة")
        return super().validate(attrs)

    def create(self, validated_data):
        validated_data["role"] = User.UserRoles.CompanyOwner
        validated_data["email"] = validated_data.get(
            "email", validated_data["phone_number"] + "@petro.com"
        )
        validated_data["password"] = make_password(validated_data["password"])
        return CompanyUser.objects.create(**validated_data)

    def update(self, instance, validated_data):
        if "password" in validated_data:
            validated_data["password"] = make_password(validated_data["password"])
        return super().update(instance, validated_data)


class ListCompanyOwnerSerializer(serializers.ModelSerializer):
    company = CompanyNameSerializer()
    created_by = SingleUserSerializer()
    updated_by = SingleUserSerializer()

    class Meta:
        model = CompanyUser
        fields = [
            "id",
            "name",
            "email",
            "phone_number",
            "role",
            "created",
            "modified",
            "created_by",
            "updated_by",
            "company_id",
            "company",
        ]


class ListCompanyBranchManagerSerializer(serializers.ModelSerializer):
    company = CompanyNameSerializer()
    created_by = SingleUserSerializer()
    updated_by = SingleUserSerializer()

    class Meta:
        model = CompanyUser
        fields = [
            "id",
            "name",
            "email",
            "phone_number",
            "role",
            "created",
            "modified",
            "created_by",
            "updated_by",
            "company_id",
            "company",
        ]


class RetrieveCompanyBranchManagerSerializer(serializers.ModelSerializer):
    company = CompanyNameSerializer()
    created_by = SingleUserSerializer()
    updated_by = SingleUserSerializer()
    company_branches = serializers.SerializerMethodField()

    class Meta:
        model = CompanyUser
        fields = [
            "id",
            "name",
            "email",
            "phone_number",
            "role",
            "company_branches",
            "created",
            "modified",
            "created_by",
            "updated_by",
            "company_id",
            "company",
        ]

    def get_company_branches(self, obj):
        # keyed by id: older edits could link the same branch twice
        branches = {
            link.company_branch_id: link.company_branch
            for link in obj.company_branch_managers.all()
        }
        return [{"id": branch.id, "name": branch.name} for branch in branches.values()]


class CompanyBranchManagerSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(required=False)
    password = serializers.CharField(required=True, write_only=True)
    company_branches = serializers.ListField(
        child=serializers.IntegerField(), required=False
    )
    company_id = serializers.IntegerField(required=False)

    class Meta:
        model = CompanyUser
        fields = [
            "id",
            "name",
            "email",
            "phone_number",
            "role",
            "company_id",
            "password",
            "company_branches",
        ]
        # Never taken from the request: a writable role is a way to become admin.
        read_only_fields = ["role"]

    def validate(self, attrs):
        request = self.context["request"]
        # Company users act on their own company only.
        if request.user.role in COMPANY_ROLES:
            attrs.pop("company_id", None)
            company_id = request.company_id
        else:
            company_id = attrs.get("company_id") or getattr(
                self.instance, "company_id", None
            )
            if not Company.objects.filter(id=company_id).exists():
                raise CustomValidationError("لازم اختيار الشركة")
        branches = set(attrs.get("company_branches", []))
        if CompanyBranch.objects.filter(
            id__in=branches, company_id=company_id
        ).count() != len(branches):
            raise CustomValidationError("بعض الفروع غير موجودة في الشركة")
        return attrs

    def create(self, validated_data):
        validated_data["role"] = User.UserRoles.CompanyBranchManager
        validated_data["email"] = validated_data.get(
            "email", validated_data["phone_number"] + "@petro.com"
        )
        validated_data["password"] = make_password(validated_data["password"])
        if self.context["request"].user.role == User.UserRoles.CompanyOwner:
            validated_data["company_id"] = self.context["request"].company_id
        company_branches = validated_data.pop("company_branches", None)
        company_user = CompanyUser.objects.create(**validated_data)
        if company_branches:
            CompanyBranchManager.objects.bulk_create(
                [
                    CompanyBranchManager(
                        user=company_user,
                        company_branch_id=branch,
                        created_by=self.context["request"].user,
                        updated_by=self.context["request"].user,
                    )
                    for branch in company_branches
                ]
            )
        return company_user

    def update(self, instance, validated_data):
        if self.context["request"].user.role == User.UserRoles.CompanyOwner:
            validated_data["company_id"] = self.context["request"].company_id
        if "password" in validated_data:
            validated_data["password"] = make_password(validated_data["password"])
        company_branches = validated_data.pop("company_branches", None)
        instance = super().update(instance, validated_data)
        # The sent list replaces the manager's branches; not sent leaves them.
        if company_branches is not None:
            links = instance.company_branch_managers.all()
            links.exclude(company_branch_id__in=company_branches).delete()
            current = set(links.values_list("company_branch_id", flat=True))
            CompanyBranchManager.objects.bulk_create(
                [
                    CompanyBranchManager(
                        user=instance,
                        company_branch_id=branch,
                        created_by=self.context["request"].user,
                        updated_by=self.context["request"].user,
                    )
                    for branch in set(company_branches) - current
                ]
            )
        return instance
