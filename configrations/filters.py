import django_filters

from configrations.models import CompanySnapshot, StationSnapshot


class CompanySnapshotFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(
        field_name="created__date",
        lookup_expr="gte",
        help_text="Snapshots taken on or after this day, e.g. date_from=YYYY-MM-DD",
    )
    date_to = django_filters.DateFilter(
        field_name="created__date",
        lookup_expr="lte",
        help_text="Snapshots taken on or before this day, e.g. date_to=YYYY-MM-DD",
    )

    class Meta:
        model = CompanySnapshot
        fields = ["company", "date_from", "date_to"]


class StationSnapshotFilter(django_filters.FilterSet):
    date_from = django_filters.DateFilter(
        field_name="created__date",
        lookup_expr="gte",
        help_text="Snapshots taken on or after this day, e.g. date_from=YYYY-MM-DD",
    )
    date_to = django_filters.DateFilter(
        field_name="created__date",
        lookup_expr="lte",
        help_text="Snapshots taken on or before this day, e.g. date_to=YYYY-MM-DD",
    )

    class Meta:
        model = StationSnapshot
        fields = ["station", "date_from", "date_to"]
