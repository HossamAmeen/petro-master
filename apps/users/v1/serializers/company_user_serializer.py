from django.contrib.auth.hashers import make_password
from rest_framework import serializers

from apps.companies.api.v1.serializers.company_serializer import CompanyNameSerializer
from apps.companies.models.company_models import Company, CompanyBranch
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.constants import DASHBOARD_ROLES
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
        # Only CompanyOwnerViewSet uses this serializer, and it is dashboard-only.
        if self.context["request"].user.role in DASHBOARD_ROLES:  # pragma: no branch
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
        from apps.companies.api.v1.serializers.branch_serializers import (
            ListCompanyBranchNameSerializer,
        )

        branches = CompanyBranch.objects.filter(managers__user=obj)
        return ListCompanyBranchNameSerializer(branches, many=True).data


class CompanyBranchManagerSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(required=False)
    password = serializers.CharField(required=True, write_only=True)
    # Only a dashboard user picks the company, and only on create. A company
    # owner always adds managers to the company in its token.
    company_id = serializers.IntegerField(required=False)
    company_branches = serializers.ListField(
        child=serializers.IntegerField(), required=False
    )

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
        read_only_fields = ["id", "role"]

    def validate(self, attrs):
        request = self.context["request"]
        if self.instance is not None:
            # A manager stays in the company it was created in.
            company_id = self.instance.company_id
        elif request.user.role in DASHBOARD_ROLES:
            company_id = attrs.get("company_id")
        else:
            company_id = request.company_id
        if not Company.objects.filter(id=company_id).exists():
            raise CustomValidationError("لازم اختيار الشركة")
        attrs["company_id"] = company_id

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
        company_branches = validated_data.pop("company_branches", None)
        company_user = CompanyUser.objects.create(**validated_data)
        self._assign_branches(company_user, company_branches)
        return company_user

    def update(self, instance, validated_data):
        if "password" in validated_data:
            validated_data["password"] = make_password(validated_data["password"])
        company_branches = validated_data.pop("company_branches", None)
        instance = super().update(instance, validated_data)
        self._assign_branches(instance, company_branches)
        return instance

    def _assign_branches(self, user, company_branches):
        if not company_branches:
            return
        CompanyBranchManager.objects.bulk_create(
            [
                CompanyBranchManager(
                    user=user,
                    company_branch_id=branch,
                    created_by=self.context["request"].user,
                    updated_by=self.context["request"].user,
                )
                for branch in set(company_branches)
            ]
        )
