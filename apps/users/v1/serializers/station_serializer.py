from django.contrib.auth.hashers import make_password
from drf_spectacular.utils import extend_schema_serializer
from rest_framework import serializers

from apps.shared.base_exception_class import CustomValidationError
from apps.shared.constants import DASHBOARD_ROLES, STATION_ADMIN_ROLES
from apps.stations.api.v1.serializers import (
    SingleStationBranchSerializer,
    StationBranchWithDistrictSerializer,
    StationNameSerializer,
)
from apps.stations.models.stations_models import Station, StationBranch
from apps.users.models import StationBranchManager, StationOwner, User, Worker


class SingleWorkerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Worker
        fields = ["id", "name", "phone_number"]


class ListWorkerSerializer(serializers.ModelSerializer):
    station_branch = SingleStationBranchSerializer()

    class Meta:
        model = Worker
        fields = ["id", "name", "phone_number", "station_branch"]


@extend_schema_serializer(exclude_fields=["email"])
class CreateWorkerSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(required=False)
    password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)
    station_branch = serializers.PrimaryKeyRelatedField(
        queryset=StationBranch.objects.all(), required=True, allow_null=False
    )
    phone_number = serializers.CharField(
        error_messages={"unique": "هذا الرقم موجود بالفعل"}
    )

    def validate_phone_number(self, phone_number):
        if User.objects.filter(phone_number=phone_number).exists():
            raise CustomValidationError("هذا الرقم موجود بالفعل.")
        return phone_number

    def validate(self, attrs):
        if attrs["password"] != attrs["confirm_password"]:
            raise CustomValidationError("Passwords do not match.")

        return attrs

    class Meta:
        model = Worker
        fields = [
            "id",
            "name",
            "phone_number",
            "email",
            "station_branch",
            "password",
            "confirm_password",
        ]

    def create(self, validated_data):
        validated_data["role"] = User.UserRoles.StationWorker
        validated_data["email"] = validated_data.get(
            "email", validated_data["phone_number"] + "@petro.com"
        )
        validated_data["password"] = make_password(validated_data["password"])
        validated_data.pop("confirm_password", None)
        request = self.context["request"]
        station_branch = validated_data["station_branch"]
        if request.user.role in STATION_ADMIN_ROLES:
            # check station branch related to station
            if station_branch.station_id != request.station_id:
                raise CustomValidationError(
                    message="Station branch not related to your station."
                )
        if (
            request.user.role == User.UserRoles.StationBranchManager
            and not station_branch.managers.filter(user=request.user).exists()
        ):
            raise CustomValidationError(message="Station branch is not one you manage.")
        return Worker.objects.create(**validated_data)


class UpdateWorkerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Worker
        fields = ["id", "name", "phone_number", "password", "confirm_password"]

    password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        if "password" in attrs:
            if "confirm_password" not in attrs:
                raise CustomValidationError("Confirm password is required.")
            if attrs["password"] != attrs["confirm_password"]:
                raise CustomValidationError("Passwords do not match.")
        return attrs

    def update(self, instance, validated_data):
        if "password" in validated_data:
            validated_data["password"] = make_password(validated_data["password"])
            validated_data.pop("confirm_password", None)
        return super().update(instance, validated_data)


class WorkerWithBranchSerializer(serializers.ModelSerializer):
    station_branch = StationBranchWithDistrictSerializer()

    class Meta:
        model = Worker
        fields = ["id", "name", "phone_number", "station_branch"]


class StationOwnerSerializer(serializers.ModelSerializer):
    class Meta:
        model = StationOwner
        # Listed one by one so a client can never set role, is_superuser,
        # is_staff, is_active or the audit fields.
        fields = ["id", "name", "email", "phone_number", "password", "role", "station"]
        read_only_fields = ["id", "role"]
        extra_kwargs = {"password": {"write_only": True}}

    def create(self, validated_data):
        # The model's default role is admin, so this endpoint always sets it.
        validated_data["role"] = User.UserRoles.StationOwner
        validated_data["password"] = make_password(validated_data["password"])
        return super().create(validated_data)

    def update(self, instance, validated_data):
        if "password" in validated_data:
            validated_data["password"] = make_password(validated_data["password"])
        return super().update(instance, validated_data)


class ListStationOwnerSerializer(serializers.ModelSerializer):
    station = StationNameSerializer()

    class Meta:
        model = StationOwner
        exclude = [
            "password",
            "reset_password_token",
            "reset_password_token_created_at",
        ]


class StationBranchSerializer(serializers.ModelSerializer):

    class Meta:
        model = StationBranch
        fields = "__all__"


class ListStationBranchManagerSerializer(serializers.ModelSerializer):
    station_branches = serializers.SerializerMethodField()
    station = StationNameSerializer()

    class Meta:
        model = StationOwner
        fields = ["id", "name", "phone_number", "email", "station", "station_branches"]

    def get_station_branches(self, obj):
        return StationBranchSerializer(
            StationBranch.objects.filter(managers__user=obj), many=True
        ).data


@extend_schema_serializer(exclude_fields=["email"])
class StationBranchManagerCreationSerializer(serializers.ModelSerializer):
    email = serializers.EmailField(required=False)
    password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)
    station_branches = serializers.ListField(
        child=serializers.IntegerField(), required=False
    )
    station_id = serializers.IntegerField(required=False)

    class Meta:
        model = StationOwner
        fields = [
            "id",
            "name",
            "phone_number",
            "email",
            "password",
            "confirm_password",
            "station_branches",
            "station_id",
        ]

    def validate(self, attrs):
        request = self.context["request"]
        if self.instance is not None:
            # A manager stays in the station it was created in.
            station_id = self.instance.station_id
        elif request.user.role in DASHBOARD_ROLES:
            station_id = attrs.get("station_id")
        else:
            # A station owner adds managers to the station in its token.
            station_id = request.station_id
        if not Station.objects.filter(id=station_id).exists():
            raise CustomValidationError("لازم اختيار المحطة")
        attrs["station_id"] = station_id

        branches = set(attrs.get("station_branches", []))
        if StationBranch.objects.filter(
            id__in=branches, station_id=station_id
        ).count() != len(branches):
            raise CustomValidationError("بعض الفروع غير موجودة في المحطة")
        return super().validate(attrs)

    def create(self, validated_data):
        validated_data["role"] = User.UserRoles.StationBranchManager
        validated_data["email"] = validated_data.get(
            "email", validated_data["phone_number"] + "@petro.com"
        )
        if "password" not in validated_data:
            # password is a required field.
            raise CustomValidationError("كلمة المرور مطلوبة.")  # pragma: no cover
        if "confirm_password" not in validated_data:
            # confirm_password is a required field.
            raise CustomValidationError("تاكيد كلمة المرور مطلوب.")  # pragma: no cover
        if validated_data["password"] != validated_data.get("confirm_password"):
            raise CustomValidationError("كلمتا المرور غير متطابقة.")
        validated_data["password"] = make_password(validated_data["password"])
        validated_data.pop("confirm_password", None)

        station_branches = validated_data.pop("station_branches", None)

        station_manger = StationOwner.objects.create(**validated_data)
        if station_branches:
            StationBranchManager.objects.bulk_create(
                [
                    StationBranchManager(
                        user=station_manger,
                        station_branch_id=branch,
                        created_by=self.context["request"].user,
                        updated_by=self.context["request"].user,
                    )
                    for branch in station_branches
                ]
            )
        return station_manger

    def update(self, instance, validated_data):
        if "password" in validated_data:
            if "confirm_password" not in validated_data:
                raise CustomValidationError(
                    message="تاكيد كلمة المرور مطلوب.",
                    code="invalid",
                    errors=[],
                )
            if validated_data["password"] != validated_data.get("confirm_password"):
                raise CustomValidationError(
                    message="كلمتا المرور غير متطابقة.",
                    code="invalid",
                    errors=[],
                )
            validated_data["password"] = make_password(validated_data["password"])
            validated_data.pop("confirm_password", None)

        if "station_branches" in validated_data:
            instance.station_branch_managers.all().delete()
            StationBranchManager.objects.bulk_create(
                [
                    StationBranchManager(
                        user=instance,
                        station_branch_id=branch,
                        created_by=self.context["request"].user,
                        updated_by=self.context["request"].user,
                    )
                    for branch in validated_data["station_branches"]
                ]
            )
        return super().update(instance, validated_data)
