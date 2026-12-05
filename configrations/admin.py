from django.contrib import admin
from django.utils.translation import gettext_lazy as _

from apps.companies.admin import AmountRangeFilter

from .company_snapshots import company_snapshot_figures
from .models import CompanySnapshot, ConfigrationsModel, Slider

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
        # only the add form can save: change permission is off.
        for field, value in company_snapshot_figures(obj.company).items():
            setattr(obj, field, value)
        super().save_model(request, obj, form, change)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
