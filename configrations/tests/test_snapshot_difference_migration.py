from datetime import timedelta
from decimal import Decimal

import pytest
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.utils import timezone

pytestmark = pytest.mark.django_db(transaction=True)

BEFORE = [("configrations", "0009_stationsnapshot")]
AFTER = [("configrations", "0010_companysnapshot_difference_since_previous")]


def migrate(target):
    executor = MigrationExecutor(connection)
    executor.loader.build_graph()
    executor.migrate(target)
    return executor.loader.project_state(target).apps


def differences(apps, company_id):
    CompanySnapshot = apps.get_model("configrations", "CompanySnapshot")
    return list(
        CompanySnapshot.objects.filter(company_id=company_id)
        .order_by("created", "id")
        .values_list("difference", flat=True)
    )


def test_existing_snapshots_keep_only_what_moved_since_the_previous_success(
    company, other_company
):
    apps = migrate(BEFORE)
    CompanySnapshot = apps.get_model("configrations", "CompanySnapshot")
    zeros = {
        field: Decimal("0.00")
        for field in (
            "company_balance",
            "branches_balance",
            "cars_balance",
            "total_balance",
            "net_transactions",
            "total_company_cost",
        )
    }
    now = timezone.now()
    for company_id, live_totals in (
        (company.id, ["500.00", "500.00", "650.00"]),
        (other_company.id, ["-20.00"]),
    ):
        for hours, total in enumerate(live_totals):
            snapshot = CompanySnapshot.objects.create(
                company_id=company_id, difference=Decimal(total), **zeros
            )
            CompanySnapshot.objects.filter(pk=snapshot.pk).update(
                created=now + timedelta(hours=hours)
            )

    apps = migrate(AFTER)

    assert differences(apps, company.id) == [
        Decimal("500.00"),
        Decimal("0.00"),
        Decimal("150.00"),
    ]
    assert differences(apps, other_company.id) == [Decimal("-20.00")]

    apps = migrate(BEFORE)

    assert differences(apps, company.id) == [
        Decimal("500.00"),
        Decimal("500.00"),
        Decimal("650.00"),
    ]
