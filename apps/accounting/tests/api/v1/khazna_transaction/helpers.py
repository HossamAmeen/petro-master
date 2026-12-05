from django.urls import reverse

DASHBOARD_USERS = ["admin_user", "customer_support_user", "finance_user"]
COMPANY_AND_STATION_USERS = [
    "company_owner",
    "company_branch_manager",
    "station_owner",
    "branch_manager",
    "station_worker",
]


def transaction_list_url():
    return reverse("transaction-list")


def transaction_detail_url(pk):
    return reverse("transaction-detail", kwargs={"pk": pk})
