from decimal import Decimal

from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce

from apps.accounting.models import CompanyKhaznaTransaction
from apps.companies.models.company_cash_models import CompanyCashRequest
from apps.companies.models.company_models import CompanyBranch
from apps.companies.models.operation_model import CarOperation

ZERO = Decimal("0.00")
MONEY_FIELD = DecimalField(max_digits=16, decimal_places=2)

APPROVED = CompanyKhaznaTransaction.TransactionStatus.APPROVED
PENDING = CompanyKhaznaTransaction.TransactionStatus.PENDING
DECLINED = CompanyKhaznaTransaction.TransactionStatus.DECLINED


def _amount(condition=None):
    """Sum of ``amount`` over the rows matching ``condition``, never NULL."""
    return Coalesce(
        Sum("amount", filter=condition), Value(ZERO), output_field=MONEY_FIELD
    )


def _sum(field, condition=None):
    return Coalesce(Sum(field, filter=condition), Value(ZERO), output_field=MONEY_FIELD)


def _money(value):
    if value is None:
        value = ZERO
    if not isinstance(value, Decimal):
        value = Decimal(str(value))
    return value.quantize(Decimal("0.01"))


def _branch_rows(company):
    """One row per branch: its own balance plus the balance held by its cars."""
    return list(
        CompanyBranch.objects.filter(company=company)
        .annotate(
            cars_count=Count("cars", distinct=True),
            cars_balance=_sum("cars__balance"),
        )
        .order_by("id")
        .values("id", "name", "balance", "cars_count", "cars_balance")
    )


def collect_company_balance_details(company):
    """Where the money of ``company`` is held: itself, its branches, its cars."""
    branches = [
        {**row, "total_balance": row["balance"] + row["cars_balance"]}
        for row in _branch_rows(company)
    ]
    branches_balance = _money(sum((row["balance"] for row in branches), ZERO))
    cars_balance = _money(sum((row["cars_balance"] for row in branches), ZERO))
    return {
        "own_balance": _money(company.balance),
        "branches_count": len(branches),
        "branches_balance": branches_balance,
        "cars_count": sum(row["cars_count"] for row in branches),
        "cars_balance": cars_balance,
        "total_balance": _money(company.balance) + branches_balance + cars_balance,
        "branches": branches,
    }


def _transactions(company):
    """Khazna movements for the company, split by what they did to a balance.

    ``is_incoming`` is read from the khazna's side: an incoming transaction took
    money out of the company/branch balance, an outgoing one topped it up.
    Internal rows are the company's own transfers (company -> branch, operation
    deductions), so they are reported apart from the real money in and out.
    """
    approved_external = Q(status=APPROVED, is_internal=False)
    credit = approved_external & ~Q(is_incoming=True)
    debit = approved_external & Q(is_incoming=True)

    totals = CompanyKhaznaTransaction.objects.filter(company=company).aggregate(
        count=Count("id"),
        deposits=_amount(credit),
        deposits_count=Count("id", filter=credit),
        withdrawals=_amount(debit),
        withdrawals_count=Count("id", filter=debit),
        pending_amount=_amount(Q(status=PENDING)),
        pending_count=Count("id", filter=Q(status=PENDING)),
        declined_amount=_amount(Q(status=DECLINED)),
        declined_count=Count("id", filter=Q(status=DECLINED)),
        internal_amount=_amount(Q(is_internal=True, status=APPROVED)),
        internal_count=Count("id", filter=Q(is_internal=True)),
        unpaid_amount=_amount(Q(is_unpaid=True)),
        unpaid_count=Count("id", filter=Q(is_unpaid=True)),
    )
    totals["deposits"] = _money(totals["deposits"])
    totals["withdrawals"] = _money(totals["withdrawals"])
    totals["net_deposits"] = totals["deposits"] - totals["withdrawals"]
    for key in (
        "pending_amount",
        "declined_amount",
        "internal_amount",
        "unpaid_amount",
    ):
        totals[key] = _money(totals[key])
    return totals


def _operations(company):
    """Every car operation of the company, with what it cost the company."""
    queryset = CarOperation.objects.filter(car__branch__company=company)
    totals = queryset.aggregate(
        count=Count("id"),
        total_company_cost=_sum("company_cost"),
        total_station_cost=_sum("station_cost"),
        total_cost=_sum("cost"),
        total_profits=_sum("profits"),
        total_quantity=_sum("amount"),
    )
    for key, value in totals.items():
        if key != "count":
            totals[key] = _money(value)

    totals["by_status"] = [
        {
            "status": row["status"],
            "count": row["count"],
            "company_cost": _money(row["company_cost"]),
        }
        for row in queryset.values("status")
        .annotate(count=Count("id"), company_cost=_sum("company_cost"))
        .order_by("status")
    ]
    return totals


def _cash_requests(company):
    """Driver cash requests: money is debited when the request is raised and
    given back only when it is rejected, so anything not rejected is spent."""
    queryset = CompanyCashRequest.objects.filter(
        Q(company=company) | Q(driver__branch__company=company)
    ).distinct()
    not_rejected = ~Q(status=CompanyCashRequest.Status.REJECTED)
    in_progress = Q(status=CompanyCashRequest.Status.IN_PROGRESS)

    totals = queryset.aggregate(
        count=Count("id"),
        total_amount=_amount(),
        spent_company_cost=_sum("company_cost", not_rejected),
        spent_count=Count("id", filter=not_rejected),
        in_progress_amount=_amount(in_progress),
        in_progress_count=Count("id", filter=in_progress),
    )
    for key, value in totals.items():
        if not key.endswith("count"):
            totals[key] = _money(value)

    totals["by_status"] = [
        {
            "status": row["status"],
            "count": row["count"],
            "company_cost": _money(row["company_cost"]),
        }
        for row in queryset.values("status")
        .annotate(count=Count("id"), company_cost=_sum("company_cost"))
        .order_by("status")
    ]
    return totals


def _directional_transactions(company):
    """Approved, non-internal khazna rows that carry a direction.

    The rows ``generate_company_transaction`` writes for a cash request or a
    cloned operation have no direction (``is_incoming`` NULL): they are left
    out, because what they cost is counted from the cash request or the
    operation itself.
    """
    rows = Q(status=APPROVED, is_internal=False)
    credit = rows & Q(is_incoming=False)
    debit = rows & Q(is_incoming=True)
    totals = CompanyKhaznaTransaction.objects.filter(company=company).aggregate(
        deposits=_amount(credit),
        deposits_count=Count("id", filter=credit),
        withdrawals=_amount(debit),
        withdrawals_count=Count("id", filter=debit),
    )
    totals["deposits"] = _money(totals["deposits"])
    totals["withdrawals"] = _money(totals["withdrawals"])
    totals["net_deposits"] = totals["deposits"] - totals["withdrawals"]
    return totals


def _spent_cash_requests(company):
    """Cash requests that still hold their ``company_cost``: it is taken off a
    balance when the request is raised and given back only on rejection."""
    requests = CompanyCashRequest.objects.filter(
        Q(company=company) | Q(driver__branch__company=company)
    )
    totals = (
        CompanyCashRequest.objects.filter(
            pk__in=requests.values("pk"),
        )
        .exclude(status=CompanyCashRequest.Status.REJECTED)
        .aggregate(count=Count("id"), total_company_cost=_sum("company_cost"))
    )
    totals["total_company_cost"] = _money(totals["total_company_cost"])
    return totals


def collect_transactions_vs_operations(company):
    """Real money moved for ``company`` next to what its car operations and
    cash requests cost.

    Transactions are the approved, non-internal khazna rows that have a
    direction: an incoming one took money out of the company, an outgoing one
    put money in. Operations are the completed ones, since an operation only
    charges a balance when it completes. Cash requests are the ones not
    rejected, since a request charges a balance as soon as it is raised.

    Also shows how much money is currently held (company balance, branch
    balances, car balances) and the reconciliation difference:
        difference = net_transactions - total_company_cost
                     - cash_requests_cost - total_held_balance
    """
    transactions = _directional_transactions(company)
    cash_requests = _spent_cash_requests(company)
    operations = CarOperation.objects.filter(
        car__branch__company=company,
        status=CarOperation.OperationStatus.COMPLETED,
    ).aggregate(
        count=Count("id"),
        total_cost=_sum("cost"),
        total_company_cost=_sum("company_cost"),
    )
    net = transactions["net_deposits"]
    total_cost = _money(operations["total_cost"])
    total_company_cost = _money(operations["total_company_cost"])

    # Current balances
    branches = _branch_rows(company)
    company_balance = _money(company.balance)
    branches_balance = _money(
        sum((Decimal(str(row["balance"])) for row in branches), ZERO)
    )
    cars_balance = _money(
        sum((Decimal(str(row["cars_balance"])) for row in branches), ZERO)
    )
    total_held_balance = company_balance + branches_balance + cars_balance

    # net transactions - what operations and cash requests cost
    # - what is currently held in balances
    cash_requests_cost = cash_requests["total_company_cost"]
    reconciliation_difference = _money(
        net - total_company_cost - cash_requests_cost - total_held_balance
    )

    return {
        "transactions": {
            "deposits": transactions["deposits"],
            "deposits_count": transactions["deposits_count"],
            "withdrawals": transactions["withdrawals"],
            "withdrawals_count": transactions["withdrawals_count"],
            "net": net,
        },
        "operations": {
            "count": operations["count"],
            "total_cost": total_cost,
            "total_company_cost": total_company_cost,
        },
        "cash_requests": {
            "count": cash_requests["count"],
            "total_company_cost": cash_requests_cost,
        },
        "balances": {
            "branches_count": len(branches),
            "cars_count": sum(row["cars_count"] for row in branches),
            "company_balance": company_balance,
            "branches_balance": branches_balance,
            "cars_balance": cars_balance,
            "total_held_balance": total_held_balance,
        },
        "cost_difference": net - total_cost,
        "company_cost_difference": net - total_company_cost,
        "reconciliation_difference": reconciliation_difference,
    }


def collect_company_balance_check(company):
    """Gather every money movement of ``company`` and reconcile it against the
    balances currently held by the company, its branches and its cars."""
    branches = _branch_rows(company)
    branches_balance = _money(sum((row["balance"] for row in branches), ZERO))
    cars_balance = _money(sum((row["cars_balance"] for row in branches), ZERO))
    company_balance = _money(company.balance)
    total_balance = company_balance + branches_balance + cars_balance

    transactions = _transactions(company)
    operations = _operations(company)
    cash_requests = _cash_requests(company)

    expected_balance = _money(
        transactions["net_deposits"]
        - operations["total_company_cost"]
        - cash_requests["spent_company_cost"]
    )
    difference = _money(total_balance - expected_balance)

    return {
        "company": {
            "id": company.id,
            "name": company.name,
            "is_active": company.is_active,
        },
        "balances": {
            "company_balance": company_balance,
            "branches_balance": branches_balance,
            "cars_balance": cars_balance,
            "total_balance": total_balance,
            "branches_count": len(branches),
            "cars_count": sum(row["cars_count"] for row in branches),
        },
        "transactions": transactions,
        "operations": operations,
        "cash_requests": cash_requests,
        "reconciliation": {
            "expected_balance": expected_balance,
            "actual_balance": total_balance,
            "difference": difference,
            "is_balanced": difference == ZERO,
        },
        "branches": [
            {
                "id": row["id"],
                "name": row["name"],
                "balance": _money(row["balance"]),
                "cars_count": row["cars_count"],
                "cars_balance": _money(row["cars_balance"]),
                "total_balance": _money(row["balance"]) + _money(row["cars_balance"]),
            }
            for row in branches
        ],
    }
