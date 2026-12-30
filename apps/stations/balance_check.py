from decimal import Decimal

from django.db.models import Count, DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce

from apps.accounting.models import StationKhaznaTransaction
from apps.companies.models.company_cash_models import CompanyCashRequest
from apps.companies.models.operation_model import CarOperation
from apps.stations.models.stations_models import StationBranch

ZERO = Decimal("0.00")
MONEY_FIELD = DecimalField(max_digits=16, decimal_places=2)

APPROVED = StationKhaznaTransaction.TransactionStatus.APPROVED


def _sum(field, condition=None):
    return Coalesce(Sum(field, filter=condition), Value(ZERO), output_field=MONEY_FIELD)


def _money(value):
    return Decimal(str(value if value is not None else ZERO)).quantize(Decimal("0.01"))


def collect_station_balance_details(station):
    """Where the money of ``station`` is held: itself and its branches."""
    branches = list(
        StationBranch.objects.filter(station=station)
        .order_by("id")
        .values("id", "name", "balance")
    )
    branches_balance = _money(sum((row["balance"] for row in branches), ZERO))
    return {
        "own_balance": _money(station.balance),
        "branches_count": len(branches),
        "branches_balance": branches_balance,
        "total_balance": _money(station.balance) + branches_balance,
        "branches": branches,
    }


def collect_station_reconciliation(station):
    """Money moved for ``station`` next to what it earned, and what it holds.

    Transactions are the approved, non-internal khazna rows that carry a
    direction (``is_incoming`` set). The rows ``generate_station_transaction``
    writes for an operation or a cash request have no direction: they are not
    counted here, because the operation's or cash request's ``station_cost``
    is counted from its own table. A direction is read as on the balance: an
    incoming row took money off the station's balance, an outgoing one added
    to it.

    Operations are the completed ones at the station's branches and cash
    requests the approved ones; each took its ``station_cost`` off the branch
    balance.

        difference = net_transactions - total_station_cost
                     - cash_requests_cost - total_held_balance
    """
    transactions = StationKhaznaTransaction.objects.filter(
        station=station,
        status=APPROVED,
        is_internal=False,
        is_incoming__isnull=False,
    ).aggregate(
        deposits=_sum("amount", Q(is_incoming=False)),
        withdrawals=_sum("amount", Q(is_incoming=True)),
    )
    deposits = _money(transactions["deposits"])
    withdrawals = _money(transactions["withdrawals"])
    net = deposits - withdrawals

    operations = CarOperation.objects.filter(
        station_branch__station=station,
        status=CarOperation.OperationStatus.COMPLETED,
    ).aggregate(count=Count("id"), total_station_cost=_sum("station_cost"))
    total_station_cost = _money(operations["total_station_cost"])

    cash_requests = CompanyCashRequest.objects.filter(
        station_branch__station=station,
        status=CompanyCashRequest.Status.APPROVED,
    ).aggregate(count=Count("id"), total_station_cost=_sum("station_cost"))
    cash_requests_cost = _money(cash_requests["total_station_cost"])

    branches = StationBranch.objects.filter(station=station).aggregate(
        count=Count("id"), balance=_sum("balance")
    )
    station_balance = _money(station.balance)
    branches_balance = _money(branches["balance"])
    total_held_balance = station_balance + branches_balance

    difference = _money(
        net - total_station_cost - cash_requests_cost - total_held_balance
    )

    return {
        "transactions": {
            "deposits": deposits,
            "withdrawals": withdrawals,
            "net": net,
        },
        "operations": {
            "count": operations["count"],
            "total_station_cost": total_station_cost,
        },
        "cash_requests": {
            "count": cash_requests["count"],
            "total_station_cost": cash_requests_cost,
        },
        "balances": {
            "branches_count": branches["count"],
            "station_balance": station_balance,
            "branches_balance": branches_balance,
            "total_held_balance": total_held_balance,
        },
        "reconciliation_difference": difference,
    }
