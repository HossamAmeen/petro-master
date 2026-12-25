from django_filters import rest_framework as django_filters

from apps.companies.models.company_models import Car, Company, CompanyBranch, Driver
from apps.companies.models.operation_model import CarOperation
from apps.geo.models import City


class CompanyBranchFilter(django_filters.FilterSet):
    city = django_filters.ModelChoiceFilter(
        queryset=City.objects.all(), field_name="district__city"
    )

    class Meta:
        model = CompanyBranch
        fields = ["company", "city"]


class CarOperationFilter(django_filters.FilterSet):
    start_date = django_filters.DateFilter(
        field_name="start_time__date",
        lookup_expr="gte",
        label="start_date_from",
        help_text="Filter by start date from example start_date_from=YYYY-MM-DD",
    )
    end_date = django_filters.DateFilter(
        field_name="end_time__date",
        lookup_expr="lte",
        label="end_date_to",
        help_text="Filter by end date to example end_date_to=YYYY-MM-DD",
    )
    status = django_filters.CharFilter(
        method="filter_by_status",
        help_text="Filter by status example statusing=pending,in_progress,completed,cancelled",
    )
    station = django_filters.NumberFilter(
        field_name="station_branch__station",
    )
    balance_source = django_filters.ChoiceFilter(
        choices=Car.BalanceSource.choices,
        help_text="Filter by the one balance that paid: car, branch or company",
    )

    def filter_by_status(self, queryset, name, value):
        status_values = value.split(",")
        return queryset.filter(status__in=status_values)

    class Meta:
        model = CarOperation
        fields = [
            "car",
            "driver",
            "station",
            "station_branch",
            "worker",
            "service",
            "start_date",
            "end_date",
            "status",
            "balance_source",
        ]


class CarFilter(django_filters.FilterSet):
    fuel_type = django_filters.CharFilter(
        method="filter_by_fuel_type",
        help_text="Filter by fuel type example fuel_type=diesel,solar,electric",
    )
    company = django_filters.NumberFilter(field_name="branch__company")

    def filter_by_fuel_type(self, queryset, name, value):
        fuel_type_values = value.split(",")
        return queryset.filter(fuel_type__in=fuel_type_values)

    class Meta:
        model = Car
        fields = [
            "branch",
            "fuel_type",
            "city",
            "is_with_odometer",
            "company",
        ]


class DriverFilter(django_filters.FilterSet):
    city = django_filters.NumberFilter(field_name="branch__district__city")
    company = django_filters.NumberFilter(field_name="branch__company")
    lincense_expiration_date__from = django_filters.DateFilter(
        field_name="lincense_expiration_date",
        lookup_expr="gte",
        label="lincense_expiration_date_from",
        help_text="Filter by lincense expiration date from example lincense_expiration_date_from=YYYY-MM-DD",
    )
    lincense_expiration_date__to = django_filters.DateFilter(
        field_name="lincense_expiration_date",
        lookup_expr="lte",
        label="lincense_expiration_date_to",
        help_text="Filter by lincense expiration date to example lincense_expiration_date_to=YYYY-MM-DD",
    )

    class Meta:
        model = Driver
        fields = [
            "branch",
            "city",
            "lincense_expiration_date__from",
            "lincense_expiration_date__to",
            "company",
        ]


class CompanyFilter(django_filters.FilterSet):
    city = django_filters.ModelChoiceFilter(
        queryset=City.objects.all(), field_name="district__city"
    )

    class Meta:
        model = Company
        fields = ["district", "city"]
