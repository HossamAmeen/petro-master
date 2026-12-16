from django.db import transaction
from rest_framework import serializers

from apps.accounting.models import (
    CompanyKhaznaTransaction,
    KhaznaTransaction,
    StationKhaznaTransaction,
)
from apps.companies.api.v1.serializers.branch_serializers import (
    ListCompanyBranchNameSerializer,
)
from apps.companies.api.v1.serializers.company_serializer import (
    CompanyNameSerializer,
)
from apps.companies.models.company_models import CompanyBranch
from apps.notifications.models import Notification
from apps.shared.base_exception_class import CustomValidationError
from apps.shared.generate_code import generate_unique_code
from apps.shared.locks import locked_status
from apps.stations.api.v1.serializers import (
    StationBranchWithDistrictSerializer,
    StationNameSerializer,
)
from apps.users.models import CompanyUser, StationOwner
from apps.users.v1.serializers.user_serializers import SingleUserSerializer


class TransactionCreatorSerializer(serializers.Serializer):
    """Who wrote a transaction, without contact details: company users see
    rows written by platform staff and station workers."""

    id = serializers.IntegerField()
    name = serializers.CharField()


class ListCompanyKhaznaTransactionSerializer(serializers.ModelSerializer):
    created_by = TransactionCreatorSerializer(read_only=True)

    class Meta:
        model = CompanyKhaznaTransaction
        fields = "__all__"


class ListCompanyHomeKhaznaTransactionSerializer(serializers.ModelSerializer):
    """Recent transactions on the company home page.

    The company mobile app reads ``created_by`` as a plain user id (an int) and
    fails on the whole home page when it gets an object. Keep ``created_by`` the
    model's id; the creator's id and name are under ``created_by_user``.
    """

    created_by_user = TransactionCreatorSerializer(source="created_by", read_only=True)

    class Meta:
        model = CompanyKhaznaTransaction
        fields = "__all__"


class ListCompanyKhaznaTransactionForDashboardSerializer(serializers.ModelSerializer):
    company = CompanyNameSerializer()
    company_branch = ListCompanyBranchNameSerializer()
    created_by = SingleUserSerializer()
    updated_by = SingleUserSerializer()

    class Meta:
        model = CompanyKhaznaTransaction
        fields = "__all__"


class CreateCompanyKhaznaTransactionSerializer(serializers.ModelSerializer):
    company_branch = serializers.PrimaryKeyRelatedField(
        queryset=CompanyBranch.objects.all(),
        required=True,
    )

    class Meta:
        model = CompanyKhaznaTransaction
        exclude = ("created_by", "updated_by", "reference_code", "is_internal")

    def validate(self, attrs):
        if attrs.get("company") != attrs["company_branch"].company:
            raise CustomValidationError("الشركة غير مطابقة للفرع")
        return attrs

    def create(self, validated_data):
        validated_data["reference_code"] = generate_unique_code(
            model=CompanyKhaznaTransaction,
            look_up="reference_code",
            min_value=10**8,
            max_value=10**9,
        )
        validated_data["company"] = validated_data["company_branch"].company
        instance = super().create(validated_data)

        if instance.status == CompanyKhaznaTransaction.TransactionStatus.APPROVED:
            users_to_notify = list(
                CompanyUser.objects.filter(
                    company=instance.company,
                    role=CompanyUser.UserRoles.CompanyOwner,
                ).values_list("id", flat=True)
            )
            if instance.company_branch:
                instance.update_company_balance(instance.company_branch)
                users_to_notify = list(
                    CompanyUser.objects.filter(
                        company=instance.company,
                        role=CompanyUser.UserRoles.CompanyBranchManager,
                        company_branch_managers__company_branch=instance.company_branch,
                    ).values_list("id", flat=True)
                )
                message = f"تم شحن رصيد الفرع {instance.company_branch.name} برصيد {instance.amount}"
            # validate() dereferences company_branch.
            else:  # pragma: no cover
                instance.update_company_balance(instance.company)
                message = f"تم شحن رصيد الشركة {instance.company.name} برصيد {instance.amount}"
            # send notifications
            for user_id in users_to_notify:
                Notification.objects.create(
                    user_id=user_id,
                    title=message,
                    description=message,
                    type=Notification.NotificationType.MONEY,
                )
        return instance


class UpdateCompanyKhaznaTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = CompanyKhaznaTransaction
        exclude = ("created_by", "updated_by", "reference_code", "is_internal")

    def validate(self, attrs):
        if attrs.get("company") != attrs["company_branch"].company:
            raise CustomValidationError("الشركة غير مطابقة للفرع")
        return attrs

    @transaction.atomic
    def update(self, instance, validated_data):
        if locked_status(instance) in [
            KhaznaTransaction.TransactionStatus.APPROVED,
            KhaznaTransaction.TransactionStatus.DECLINED,
        ]:
            raise CustomValidationError("لا يمكن اتمام عملية هيا منهيه بالفعل")

        instance = super().update(instance, validated_data)
        instance.save()

        if instance.status == KhaznaTransaction.TransactionStatus.APPROVED:
            users_to_notify = list(
                CompanyUser.objects.filter(
                    company=instance.company,
                    role=CompanyUser.UserRoles.CompanyOwner,
                ).values_list("id", flat=True)
            )
            if instance.company_branch:
                instance.update_company_balance(instance.company_branch)
                users_to_notify = list(
                    CompanyUser.objects.filter(
                        company=instance.company,
                        role=CompanyUser.UserRoles.CompanyBranchManager,
                        company_branch_managers__company_branch=instance.company_branch,
                    ).values_list("id", flat=True)
                )
                message = f"تم شحن رصيد الفرع {instance.company_branch.name} برصيد {instance.amount}"
            # validate() dereferences company_branch.
            else:  # pragma: no cover
                instance.update_company_balance(instance.company)
                message = f"تم شحن رصيد الشركة {instance.company.name} برصيد {instance.amount}"
            # send notifications
            for user_id in users_to_notify:
                Notification.objects.create(
                    user_id=user_id,
                    title=message,
                    description=message,
                    type=Notification.NotificationType.MONEY,
                )
        return instance


class StationKhaznaTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = StationKhaznaTransaction
        fields = "__all__"


class KhaznaTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = KhaznaTransaction
        fields = "__all__"


class CreateStationKhaznaTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = StationKhaznaTransaction
        exclude = ("created_by", "updated_by", "reference_code", "is_internal")

    def validate(self, attrs):
        if attrs.get("station") != attrs["station_branch"].station:
            raise CustomValidationError("المحطة غير مطابقة للفرع")
        return attrs

    def create(self, validated_data):
        validated_data["reference_code"] = generate_unique_code(
            model=StationKhaznaTransaction,
            look_up="reference_code",
            min_value=10**8,
            max_value=10**9,
        )
        instance = super().create(validated_data)

        if instance.status == KhaznaTransaction.TransactionStatus.APPROVED:
            users_to_notify = list(
                StationOwner.objects.filter(
                    station=instance.station,
                    role=StationOwner.UserRoles.StationOwner,
                ).values_list("id", flat=True)
            )
            if instance.station_branch:
                instance.update_station_balance(instance.station_branch)
                users_to_notify = list(
                    StationOwner.objects.filter(
                        station=instance.station,
                        role=StationOwner.UserRoles.StationBranchManager,
                        station_branch_managers__station_branch=instance.station_branch,
                    ).values_list("id", flat=True)
                )
                message = f"تم شحن رصيد الفرع {instance.station_branch.name} برصيد {instance.amount}"
            # validate() dereferences station_branch.
            else:  # pragma: no cover
                instance.update_station_balance(instance.station)
                message = f"تم شحن رصيد المحطة {instance.station.name} برصيد {instance.amount}"
            # send notifications
            for user_id in users_to_notify:
                Notification.objects.create(
                    user_id=user_id,
                    title=message,
                    description=message,
                    type=Notification.NotificationType.MONEY,
                )
        return instance


class UpdateStationKhaznaTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = StationKhaznaTransaction
        exclude = ("created_by", "updated_by", "reference_code", "is_internal")

    def validate(self, attrs):
        if attrs.get("station") != attrs["station_branch"].station:
            raise CustomValidationError("المحطة غير مطابقة للفرع")
        return attrs

    @transaction.atomic
    def update(self, instance, validated_data):
        if locked_status(instance) in [
            KhaznaTransaction.TransactionStatus.APPROVED,
            KhaznaTransaction.TransactionStatus.DECLINED,
        ]:
            raise CustomValidationError("لا يمكن اتمام عملية هيا منهيه بالفعل")

        instance = super().update(instance, validated_data)

        instance.save()

        if instance.status == KhaznaTransaction.TransactionStatus.APPROVED:
            users_to_notify = list(
                StationOwner.objects.filter(
                    station=instance.station,
                    role=StationOwner.UserRoles.StationOwner,
                ).values_list("id", flat=True)
            )
            if instance.station_branch:
                instance.update_station_balance(instance.station_branch)
                users_to_notify = list(
                    StationOwner.objects.filter(
                        station=instance.station,
                        role=StationOwner.UserRoles.StationBranchManager,
                        station_branch_managers__station_branch=instance.station_branch,
                    ).values_list("id", flat=True)
                )
                message = f"تم شحن رصيد الفرع {instance.station_branch.name} برصيد {instance.amount}"
            # validate() dereferences station_branch.
            else:  # pragma: no cover
                instance.update_station_balance(instance.station)
                message = f"تم شحن رصيد المحطة {instance.station.name} برصيد {instance.amount}"
            # send notifications
            for user_id in users_to_notify:
                Notification.objects.create(
                    user_id=user_id,
                    title=message,
                    description=message,
                    type=Notification.NotificationType.MONEY,
                )
        return instance


class ListStationKhaznaTransactionSerializer(serializers.ModelSerializer):
    station_branch = StationBranchWithDistrictSerializer(read_only=True)
    station = StationNameSerializer()
    created_by = SingleUserSerializer(read_only=True)
    updated_by = SingleUserSerializer(read_only=True)

    class Meta:
        model = StationKhaznaTransaction
        fields = "__all__"
