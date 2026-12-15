from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from apps.companies.admin import AmountRangeFilter

from .company_snapshots import company_snapshot_figures, lock_company
from .models import CompanySnapshot, ConfigrationsModel, Slider, StationSnapshot
from .station_snapshots import lock_station, station_snapshot_figures

# Register your models here.


admin.site.register(ConfigrationsModel)

admin.site.register(Slider)


class DifferenceRangeFilter(AmountRangeFilter):
    """Snapshots whose `difference` lies between the two bounds, both included."""

    title = _("Difference")
    parameter_name = "difference_range"
    field_name = "difference"
    icon = "fas fa-balance-scale"
    range_parameters = ("difference_min", "difference_max")


@admin.register(CompanySnapshot)
class CompanySnapshotAdmin(admin.ModelAdmin):
    """Snapshots can't be changed or deleted. "Add" asks only for the company
    and computes every figure from its live data, the same way the
    `generate_company_snapshots` command does."""

    list_display = (
        "company",
        "created",
        "branches_count",
        "cars_count",
        "total_balance",
        "net_transactions",
        "total_company_cost",
        "cash_requests_cost",
        "difference",
    )
    list_filter = (DifferenceRangeFilter,)
    list_select_related = ("company",)
    search_fields = ("company__name",)
    date_hierarchy = "created"
    autocomplete_fields = ("company",)
    readonly_fields = ("created",)

    def get_fields(self, request, obj=None):
        if obj is None:
            return ("company",)
        return super().get_fields(request, obj)

    def save_model(self, request, obj, form, change):
        # only the add form can save: change permission is off. The admin
        # wraps the save in a transaction, so the lock holds until it commits.
        lock_company(obj.company)
        for field, value in company_snapshot_figures(obj.company).items():
            setattr(obj, field, value)
        super().save_model(request, obj, form, change)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(StationSnapshot)
class StationSnapshotAdmin(admin.ModelAdmin):
    """Snapshots can't be changed or deleted. "Add" asks only for the station
    and computes every figure from its live data, the same way the
    `generate_station_snapshots` command does."""

    list_display = (
        "station",
        "created",
        "branches_count",
        "total_balance",
        "net_transactions",
        "total_station_cost",
        "cash_requests_cost",
        "difference",
    )
    list_filter = (DifferenceRangeFilter,)
    list_select_related = ("station",)
    search_fields = ("station__name",)
    date_hierarchy = "created"
    autocomplete_fields = ("station",)
    readonly_fields = ("created",)

    def get_fields(self, request, obj=None):
        if obj is None:
            return ("station",)
        return super().get_fields(request, obj)

    def save_model(self, request, obj, form, change):
        # only the add form can save: change permission is off. The admin
        # wraps the save in a transaction, so the lock holds until it commits.
        lock_station(obj.station)
        for field, value in station_snapshot_figures(obj.station).items():
            setattr(obj, field, value)
        super().save_model(request, obj, form, change)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
