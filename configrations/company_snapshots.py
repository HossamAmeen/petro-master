from apps.companies.balance_check import collect_transactions_vs_operations
from configrations.models import CompanySnapshot


def company_snapshot_figures(company):
    """The company's current balances and reconciliation difference, keyed by
    `CompanySnapshot` field name."""
    summary = collect_transactions_vs_operations(company)
    balances = summary["balances"]
    return {
        "branches_count": balances["branches_count"],
        "cars_count": balances["cars_count"],
        "company_balance": balances["company_balance"],
        "branches_balance": balances["branches_balance"],
        "cars_balance": balances["cars_balance"],
        "total_balance": balances["total_held_balance"],
        "net_transactions": summary["transactions"]["net"],
        "total_company_cost": summary["operations"]["total_company_cost"],
        "difference": summary["reconciliation_difference"],
    }


def take_company_snapshot(company):
    """Store the company's current balances and reconciliation difference."""
    return CompanySnapshot.objects.create(
        company=company, **company_snapshot_figures(company)
    )
