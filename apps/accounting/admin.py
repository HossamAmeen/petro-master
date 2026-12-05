from django import forms
from django.contrib import admin
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.urls import path, reverse

from apps.accounting.models import CompanyKhaznaTransaction, StationKhaznaTransaction
from apps.companies.models.company_models import CompanyBranch
from apps.notifications.models import Notification
from apps.shared.generate_code import generate_unique_code
from apps.shared.mixins.single_submit import (
    SingleSubmitAdminMixin,
    SingleSubmitFormMixin,
)
from apps.stations.models.stations_models import StationBranch
from apps.users.models import CompanyUser, StationOwner


def _parse_positive_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _branch_options_response(branches):
    return JsonResponse(
        {"results": [{"id": branch.id, "name": str(branch)} for branch in branches]}
    )


def _configure_dependent_branch_field(
    form,
    *,
    branch_field_name,
    parent_field_name,
    branches_url_name,
    branch_model,
    parent_fk_name,
):
    branch_field = form.fields.get(branch_field_name)
    if branch_field is None:
        return

    branch_field.required = False
    branch_field.queryset = branch_model.objects.none()

    widget = getattr(branch_field.widget, "widget", branch_field.widget)
    widget.attrs.update(
        {
            "data-branches-url": reverse(branches_url_name),
            "data-parent-field": parent_field_name,
        }
    )

    parent_id = (
        form.data.get(parent_field_name)
        or form.initial.get(parent_field_name)
        or getattr(form.instance, f"{parent_fk_name}_id", None)
    )
    if parent_id:
        branch_field.queryset = branch_model.objects.filter(
            **{f"{parent_fk_name}_id": parent_id}
        ).order_by("name")


class DirectionSelect(forms.NullBooleanSelect):
    """Incoming / outgoing, with an empty first option so nothing is preselected."""

    def __init__(self, attrs=None):
        super().__init__(attrs)
        self.choices = (
            ("unknown", "---------"),
            ("true", "وارد: يخصم المبلغ من الرصيد"),
            ("false", "صادر: يضيف المبلغ إلى الرصيد"),
        )


class RequiredDirectionField(forms.NullBooleanField):
    """Incoming or outgoing, which the admin must choose. The model column
    allows NULL (the rows the system writes have none), and NULL moves a
    balance like outgoing, so an unanswered form would add money."""

    widget = DirectionSelect

    def validate(self, value):
        if value is None:
            raise ValidationError(self.error_messages["required"], code="required")


def _require_direction(form):
    # Absent when the transaction is view-only (approved or declined).
    field = form.fields.get("is_incoming")
    if field is None:
        return
    form.fields["is_incoming"] = RequiredDirectionField(
        label=field.label, help_text=field.help_text
    )


class CompanyKhaznaTransactionForm(SingleSubmitFormMixin, forms.ModelForm):
    class Meta:
        model = CompanyKhaznaTransaction
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _configure_dependent_branch_field(
            self,
            branch_field_name="company_branch",
            parent_field_name="company",
            branches_url_name="admin:accounting_companykhaznatransaction_branches_by_company",
            branch_model=CompanyBranch,
            parent_fk_name="company",
        )
        _require_direction(self)

    def clean(self):
        cleaned_data = super().clean()
        company_branch = cleaned_data.get("company_branch")

        if company_branch and "company" in cleaned_data:
            company = cleaned_data["company"]
            company_branches = list(company.branches.values_list("id", flat=True))

            if company_branch.id not in company_branches:
                raise ValidationError(
                    {"company_branch": "هذا الفرع لا ينمتي لهذه الشركة"}
                )

        return cleaned_data


class CompanyBranchByCompanyListFilter(admin.RelatedFieldListFilter):
    template = "admin/accounting/dependent_branch_filter.html"

    def __init__(self, field, request, params, model, model_admin, field_path):
        super().__init__(field, request, params, model, model_admin, field_path)
        self.parent_filter = "company"
        self.branches_url = reverse(
            "admin:accounting_companykhaznatransaction_branches_by_company"
        )

    def field_choices(self, field, request, model_admin):
        company_id = request.GET.get("company__id__exact")
        if not company_id:
            return []
        return field.get_choices(
            include_blank=False,
            limit_choices_to={"company_id": company_id},
        )


@admin.register(CompanyKhaznaTransaction)
class CompanyKhaznaTransactionAdmin(SingleSubmitAdminMixin, admin.ModelAdmin):
    form = CompanyKhaznaTransactionForm
    list_per_page = 10
    list_max_show_all = 0  # Disable "Show all" link
    list_display = (
        "id",
        "amount",
        "is_incoming",
        "status",
        "reference_code",
        "description",
        "method",
        "company",
        "is_internal",
        "created",
        "modified",
    )
    search_fields = (
        "reference_code",
        "description",
        "company__name",
    )
    readonly_fields = (
        "id",
        "reference_code",
        "is_internal",
        "for_what",
        "reviewed_by",
        "created_with_ms",
        "modified_with_ms",
        "created_by",
        "updated_by",
    )
    list_filter = (
        "is_incoming",
        "is_internal",
        "status",
        "company",
        ("company_branch", CompanyBranchByCompanyListFilter),
    )

    def has_change_permission(self, request, obj=None):
        if obj and obj.status != CompanyKhaznaTransaction.TransactionStatus.PENDING:
            return False
        return True

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "company_branch":
            kwargs["required"] = False
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def has_delete_permission(self, request, obj=None):
        return False

    def get_urls(self):
        custom_urls = [
            path(
                "branches-by-company/",
                self.admin_site.admin_view(self.branches_by_company),
                name="accounting_companykhaznatransaction_branches_by_company",
            ),
        ]
        return custom_urls + super().get_urls()

    def branches_by_company(self, request):
        company_id = _parse_positive_int(request.GET.get("company"))
        if not company_id:
            return JsonResponse({"results": []})

        branches = CompanyBranch.objects.filter(company_id=company_id).order_by("name")
        return _branch_options_response(branches)

    def save_model(self, request, obj, form, change):
        if not obj.pk:  # Only set created_by on creation, not updates
            obj.created_by = request.user
            obj.reference_code = generate_unique_code(
                model=CompanyKhaznaTransaction,
                look_up="reference_code",
                min_value=10**8,
                max_value=10**9,
            )
            super().save_model(request, obj, form, change)
        else:
            obj.updated_by = request.user
            super().save_model(request, obj, form, change)

        company_branch = form.cleaned_data.get("company_branch")
        company_branches = list(obj.company.branches.values_list("id", flat=True))
        if company_branch and company_branch.id not in company_branches:
            raise ValidationError("Invalid company branch")
        if obj.status == CompanyKhaznaTransaction.TransactionStatus.APPROVED:
            users_to_notify = []
            if company_branch:
                obj.update_company_balance(company_branch)
                notification_message = (
                    f"تم شحن الفرع {company_branch.name} برصيد {obj.amount}"
                )
                users_to_notify = list(
                    CompanyUser.objects.filter(
                        company=company_branch.company,
                        role=CompanyUser.UserRoles.CompanyBranchManager,
                    ).values_list("id", flat=True)
                )
            else:
                obj.update_company_balance(obj.company)
                notification_message = (
                    f"تم شحن رصيد الشركة {obj.company.name} برصيد {obj.amount}"
                )
            # send notifications
            company_owner = list(
                CompanyUser.objects.filter(
                    company=obj.company, role=CompanyUser.UserRoles.CompanyOwner
                ).values_list("id", flat=True)
            )
            users_to_notify.extend(company_owner)
            for user_id in users_to_notify:
                Notification.objects.create(
                    user_id=user_id,
                    title=notification_message,
                    description=notification_message,
                    type=Notification.NotificationType.MONEY,
                )

    def created_with_ms(self, obj):
        if obj.created:
            return obj.created.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        return "-"

    created_with_ms.short_description = "Created (with ms)"

    def modified_with_ms(self, obj):
        if obj.modified:
            return obj.modified.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        return "-"

    modified_with_ms.short_description = "Modified (with ms)"

    def get_queryset(self, request):
        qs = super().get_queryset(request).select_related("company")
        return qs


class StationKhaznaTransactionForm(SingleSubmitFormMixin, forms.ModelForm):
    class Meta:
        model = StationKhaznaTransaction
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _configure_dependent_branch_field(
            self,
            branch_field_name="station_branch",
            parent_field_name="station",
            branches_url_name="admin:accounting_stationkhaznatransaction_branches_by_station",
            branch_model=StationBranch,
            parent_fk_name="station",
        )
        _require_direction(self)

    def clean(self):
        cleaned_data = super().clean()
        station_branch = cleaned_data.get("station_branch")

        if station_branch and "station" in cleaned_data:
            station = cleaned_data["station"]
            station_branches = list(station.branches.values_list("id", flat=True))

            if station_branch.id not in station_branches:
                raise ValidationError(
                    {"station_branch": "هذا الفرع لا ينتمي لهذه المحطة"}
                )

        return cleaned_data


class StationBranchByStationListFilter(admin.RelatedFieldListFilter):
    template = "admin/accounting/dependent_branch_filter.html"

    def __init__(self, field, request, params, model, model_admin, field_path):
        super().__init__(field, request, params, model, model_admin, field_path)
        self.parent_filter = "station"
        self.branches_url = reverse(
            "admin:accounting_stationkhaznatransaction_branches_by_station"
        )

    def field_choices(self, field, request, model_admin):
        station_id = request.GET.get("station__id__exact")
        if not station_id:
            return []
        return field.get_choices(
            include_blank=False,
            limit_choices_to={"station_id": station_id},
        )


@admin.register(StationKhaznaTransaction)
class StationKhaznaTransactionAdmin(SingleSubmitAdminMixin, admin.ModelAdmin):
    form = StationKhaznaTransactionForm
    list_per_page = 10
    list_max_show_all = 0  # Disable "Show all" link
    list_display = (
        "id",
        "amount",
        "is_incoming",
        "status",
        "reference_code",
        "description",
        "method",
        "station",
        "is_internal",
        "created",
        "modified",
    )
    search_fields = (
        "reference_code",
        "description",
        "station__name",
    )
    list_filter = (
        "is_incoming",
        "is_internal",
        "status",
        "station",
        ("station_branch", StationBranchByStationListFilter),
    )
    readonly_fields = (
        "id",
        "reference_code",
        "is_internal",
        "reviewed_by",
        "created",
        "modified",
        "created_by",
        "updated_by",
    )

    def get_fields(self, request, obj=None):
        fields = super().get_fields(request, obj)
        fields = [field for field in fields if field not in ["is_internal"]]
        return fields

    def has_change_permission(self, request, obj=None):
        if obj and obj.status != StationKhaznaTransaction.TransactionStatus.PENDING:
            return False
        return True

    def has_delete_permission(self, request, obj=None):
        return False

    def get_urls(self):
        custom_urls = [
            path(
                "branches-by-station/",
                self.admin_site.admin_view(self.branches_by_station),
                name="accounting_stationkhaznatransaction_branches_by_station",
            ),
        ]
        return custom_urls + super().get_urls()

    def branches_by_station(self, request):
        station_id = _parse_positive_int(request.GET.get("station"))
        if not station_id:
            return JsonResponse({"results": []})

        branches = StationBranch.objects.filter(station_id=station_id).order_by("name")
        return _branch_options_response(branches)

    def save_model(self, request, obj, form, change):

        if not obj.pk:  # Only set created_by on creation, not updates
            obj.created_by = request.user
            obj.reference_code = generate_unique_code(
                model=StationKhaznaTransaction,
                look_up="reference_code",
                min_value=10**8,
                max_value=10**9,
            )
            super().save_model(request, obj, form, change)
        else:
            obj.updated_by = request.user
            super().save_model(request, obj, form, change)

        if obj.status == StationKhaznaTransaction.TransactionStatus.APPROVED:
            users_to_notify = []
            if obj.station_branch:
                obj.update_station_balance(obj.station_branch)
                users_to_notify = list(
                    StationOwner.objects.filter(
                        station=obj.station,
                        role=StationOwner.UserRoles.StationBranchManager,
                    ).values_list("id", flat=True)
                )
                message = (
                    f"تم شحن رصيد الفرع {obj.station_branch.name} برصيد {obj.amount}"
                )
            else:
                obj.update_station_balance(obj.station)
                users_to_notify = list(
                    StationOwner.objects.filter(
                        station=obj.station, role=StationOwner.UserRoles.StationOwner
                    ).values_list("id", flat=True)
                )
                message = f"تم شحن رصيد محطة {obj.station.name} برصيد {obj.amount}"
            for user_id in users_to_notify:
                Notification.objects.create(
                    user_id=user_id,
                    title=message,
                    description=message,
                    type=Notification.NotificationType.MONEY,
                )
        super().save_model(request, obj, form, change)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "station_branch":
            kwargs["required"] = False
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_queryset(self, request):
        qs = super().get_queryset(request).select_related("station")
        return qs
