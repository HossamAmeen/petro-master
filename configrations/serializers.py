from rest_framework import serializers

from configrations.models import CompanySnapshot, ConfigrationsModel, Slider


class SliderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Slider
        fields = "__all__"


class ConfigrationsSerializer(serializers.ModelSerializer):
    class Meta:
        model = ConfigrationsModel
        fields = "__all__"


class ContactUsSerializer(serializers.Serializer):
    name = serializers.CharField()
    email = serializers.EmailField()
    message = serializers.CharField()


class CompanySnapshotCompanySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class CompanySnapshotSerializer(serializers.ModelSerializer):
    company = CompanySnapshotCompanySerializer()

    class Meta:
        model = CompanySnapshot
        fields = (
            "id",
            "company",
            "branches_count",
            "cars_count",
            "company_balance",
            "branches_balance",
            "cars_balance",
            "total_balance",
            "net_transactions",
            "total_company_cost",
            "difference",
            "created",
        )
