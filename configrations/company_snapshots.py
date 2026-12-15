from decimal import Decimal

from django.db import transaction
from django.db.models import Sum

from apps.companies.balance_check import collect_transactions_vs_operations
from apps.companies.models.company_models import Company
from apps.shared.locks import lock_rows
from configrations.models import CompanySnapshot

ZERO = Decimal("0.00")


def previous_differences(snapshots):
    """Sum of the ``difference`` of ``snapshots``, 0 when there are none."""
    return snapshots.aggregate(total=Sum("difference"))["total"] or ZERO


def company_snapshot_figures(company):
    """The company's current balances and the reconciliation difference not
    yet taken by an earlier snapshot, keyed by `CompanySnapshot` field name.

    ``difference`` is the live reconciliation difference minus the sum of the
    company's previous snapshots' differences: with a snapshot of 500 already
    stored and a live difference still 500, it is 0. Call it inside a
    transaction holding the company row (``take_company_snapshot`` does) so
    two snapshots taken at once do not both count the same movement.
    """
    summary = collect_transactions_vs_operations(company)
    balances = summary["balances"]
    already_taken = previous_differences(
        CompanySnapshot.objects.filter(company=company)
    )
    return {
        "branches_count": balances["branches_count"],
        "cars_count": balances["cars_count"],
        "company_balance": balances["company_balance"],
        "branches_balance": balances["branches_balance"],
        "cars_balance": balances["cars_balance"],
        "total_balance": balances["total_held_balance"],
        "net_transactions": summary["transactions"]["net"],
        "total_company_cost": summary["operations"]["total_company_cost"],
        "cash_requests_cost": summary["cash_requests"]["total_company_cost"],
        "difference": summary["reconciliation_difference"] - already_taken,
    }


def lock_company(company):
    """Hold the company row until the surrounding transaction ends."""
    lock_rows(Company, company.pk)


@transaction.atomic
def take_company_snapshot(company):
    """Store the company's current balances and new reconciliation difference."""
    lock_company(company)
    return CompanySnapshot.objects.create(
        company=company, **company_snapshot_figures(company)
    )
