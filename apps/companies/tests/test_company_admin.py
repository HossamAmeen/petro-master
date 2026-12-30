from decimal import Decimal

import pytest
from django.urls import reverse

from apps.accounting.models import CompanyKhaznaTransaction
from apps.companies.balance_check import collect_transactions_vs_operations
from apps.companies.models.company_cash_models import CompanyCashRequest
from apps.companies.models.operation_model import CarOperation

pytestmark = pytest.mark.django_db

APPROVED = CompanyKhaznaTransaction.TransactionStatus.APPROVED
PENDING = CompanyKhaznaTransaction.TransactionStatus.PENDING
DECLINED = CompanyKhaznaTransaction.TransactionStatus.DECLINED
COMPLETED = CarOperation.OperationStatus.COMPLETED


def report_url(company_id):
    return reverse(
        "admin:companies_company_transactions_vs_operations", args=[company_id]
    )


def change_url(company_id):
    return reverse("admin:companies_company_change", args=[company_id])


class TestCollectTransactionsVsOperations:
    @pytest.fixture(autouse=True)
    def setup(
        self,
        company,
        other_company,
        other_company_branch,
        company_transaction_factory,
        car_operation_factory,
        car_factory,
    ):
        self.company = company
        self.other_company = other_company
        self.other_company_branch = other_company_branch
        self.transaction = company_transaction_factory
        self.operation = car_operation_factory
        self.car_factory = car_factory

    def test_empty_company_is_all_zero_success(self):
        summary = collect_transactions_vs_operations(self.company)

        assert summary == {
            "transactions": {
                "deposits": Decimal("0.00"),
                "deposits_count": 0,
                "withdrawals": Decimal("0.00"),
                "withdrawals_count": 0,
                "net": Decimal("0.00"),
            },
            "operations": {
                "count": 0,
                "total_cost": Decimal("0.00"),
                "total_company_cost": Decimal("0.00"),
            },
            "cash_requests": {"count": 0, "total_company_cost": Decimal("0.00")},
            "balances": {
                # the setup's operation factory creates a branch and a car
                "branches_count": 1,
                "cars_count": 1,
                "company_balance": Decimal("0.00"),
                "branches_balance": Decimal("0.00"),
                "cars_balance": Decimal("0.00"),
                "total_held_balance": Decimal("0.00"),
            },
            "cost_difference": Decimal("0.00"),
            "company_cost_difference": Decimal("0.00"),
            "reconciliation_difference": Decimal("0.00"),
        }

    def test_only_approved_non_internal_directional_transactions_count_success(
        self,
    ):
        self.transaction(amount=Decimal("1000.00"), is_incoming=False)
        # written for a cash request or a cloned operation: counted from those
        self.transaction(amount=Decimal("500.00"), is_incoming=None)
        self.transaction(amount=Decimal("200.00"), is_incoming=True)
        self.transaction(amount=Decimal("300.00"), is_incoming=False, is_internal=True)
        self.transaction(amount=Decimal("400.00"), is_incoming=False, status=PENDING)
        self.transaction(amount=Decimal("50.00"), is_incoming=False, status=DECLINED)
        self.transaction(
            amount=Decimal("999.00"),
            is_incoming=False,
            company=self.other_company,
            company_branch=self.other_company_branch,
        )

        transactions = collect_transactions_vs_operations(self.company)["transactions"]

        assert transactions == {
            "deposits": Decimal("1000.00"),
            "deposits_count": 1,
            "withdrawals": Decimal("200.00"),
            "withdrawals_count": 1,
            "net": Decimal("800.00"),
        }

    def test_only_completed_operations_of_the_company_count_success(self):
        self.operation(
            status=COMPLETED, cost=Decimal("100.00"), company_cost=Decimal("110.00")
        )
        self.operation(
            status=COMPLETED, cost=Decimal("250.00"), company_cost=Decimal("275.00")
        )
        for status in (
            CarOperation.OperationStatus.PENDING,
            CarOperation.OperationStatus.IN_PROGRESS,
            CarOperation.OperationStatus.CANCELLED,
        ):
            self.operation(status=status)
        other_car = self.car_factory(branch=self.other_company_branch)
        self.operation(status=COMPLETED, car=other_car)

        operations = collect_transactions_vs_operations(self.company)["operations"]

        assert operations == {
            "count": 2,
            "total_cost": Decimal("350.00"),
            "total_company_cost": Decimal("385.00"),
        }

    def test_differences_subtract_operations_from_net_transactions_success(self):
        self.transaction(amount=Decimal("1000.00"), is_incoming=False)
        self.transaction(amount=Decimal("100.00"), is_incoming=True)
        self.operation(
            status=COMPLETED, cost=Decimal("300.00"), company_cost=Decimal("330.00")
        )

        summary = collect_transactions_vs_operations(self.company)

        assert summary["cost_difference"] == Decimal("600.00")
        assert summary["company_cost_difference"] == Decimal("570.00")

    def test_operations_above_transactions_give_a_negative_difference_success(self):
        self.operation(
            status=COMPLETED, cost=Decimal("100.00"), company_cost=Decimal("110.00")
        )

        summary = collect_transactions_vs_operations(self.company)

        assert summary["cost_difference"] == Decimal("-100.00")
        assert summary["company_cost_difference"] == Decimal("-110.00")

    def test_balances_are_included_in_summary_success(self, company_branch):
        from apps.companies.tests.helpers import set_balance

        set_balance(self.company, "500.00")
        set_balance(company_branch, "200.00")

        summary = collect_transactions_vs_operations(self.company)

        assert summary["balances"]["company_balance"] == Decimal("500.00")
        assert summary["balances"]["branches_balance"] == Decimal("200.00")
        assert summary["balances"]["total_held_balance"] == Decimal("700.00")

    def test_reconciliation_difference_is_net_minus_company_cost_minus_held_success(
        self, company_branch
    ):
        from apps.companies.tests.helpers import set_balance

        # Net transactions: 1000 - 100 = 900
        self.transaction(amount=Decimal("1000.00"), is_incoming=False)
        self.transaction(amount=Decimal("100.00"), is_incoming=True)
        # Completed company_cost: 330
        self.operation(
            status=COMPLETED, cost=Decimal("300.00"), company_cost=Decimal("330.00")
        )
        # Held: 200 (branch) + 0 (company) + 0 (cars) = 200
        set_balance(company_branch, "200.00")

        summary = collect_transactions_vs_operations(self.company)

        # 900 - 330 - 200 = 370
        assert summary["reconciliation_difference"] == Decimal("370.00")

    def test_cash_requests_not_rejected_are_subtracted_success(
        self, company_branch, cash_request_factory, driver_factory
    ):
        from apps.companies.tests.helpers import set_balance

        driver = driver_factory()
        other_driver = driver_factory(branch=self.other_company_branch)
        for status, cost in (
            (CompanyCashRequest.Status.IN_PROGRESS, "105.00"),
            (CompanyCashRequest.Status.APPROVED, "210.00"),
            (CompanyCashRequest.Status.REJECTED, "999.00"),
        ):
            cash_request_factory(
                company=self.company,
                driver=driver,
                status=status,
                company_cost=Decimal(cost),
            )
        cash_request_factory(
            company=self.other_company,
            driver=other_driver,
            company_cost=Decimal("777.00"),
        )
        # the approved request wrote a transaction with no direction
        self.transaction(amount=Decimal("210.00"), is_incoming=None)
        self.transaction(amount=Decimal("1000.00"), is_incoming=False)
        # what is left after both requests took their cost off the branch
        set_balance(company_branch, "685.00")

        summary = collect_transactions_vs_operations(self.company)

        assert summary["cash_requests"] == {
            "count": 2,
            "total_company_cost": Decimal("315.00"),
        }
        # 1000 in - 315 cash requests - 685 held
        assert summary["reconciliation_difference"] == Decimal("0.00")


class TestTransactionsVsOperationsAdminView:
    @pytest.fixture(autouse=True)
    def setup(self, admin_session, admin_client, company):
        """`admin_session` comes first: `admin_client` logs in on setup."""
        self.client = admin_client
        self.company = company
        self.url = report_url(company.id)

    def test_company_change_page_shows_the_button_success(self):
        response = self.client.get(change_url(self.company.id))

        assert response.status_code == 200
        assert self.url in response.content.decode()

    def test_report_renders_the_totals_and_difference_success(
        self, company_transaction_factory, car_operation_factory
    ):
        company_transaction_factory(amount=Decimal("1500.00"), is_incoming=False)
        car_operation_factory(
            status=COMPLETED, cost=Decimal("400.00"), company_cost=Decimal("440.00")
        )

        response = self.client.get(self.url)

        assert response.status_code == 200
        assert response.context["original"] == self.company
        assert response.context["summary"] == collect_transactions_vs_operations(
            self.company
        )
        content = response.content.decode()
        # floatformat:"2g" drops trailing zeros: 1500.00 → 1,500 etc.
        assert "1,500" in content
        assert "440" in content  # company_cost
        assert "1,060" in content  # net - company_cost (1500 - 440)

    def test_report_links_to_the_matching_lists_success(self):
        response = self.client.get(self.url)

        transactions_url = response.context["transactions_url"]
        operations_url = response.context["operations_url"]
        assert transactions_url.startswith(
            reverse("admin:accounting_companykhaznatransaction_changelist")
        )
        assert f"company__id__exact={self.company.id}" in transactions_url
        assert "is_internal__exact=0" in transactions_url
        assert "status__exact=approved" in transactions_url
        assert operations_url.startswith(
            reverse("admin:companies_caroperation_changelist")
        )
        assert f"car__branch__company__id__exact={self.company.id}" in operations_url
        assert "status__exact=completed" in operations_url
        # the changelists redirect to "?e=1" when a filter parameter is invalid
        assert self.client.get(transactions_url).status_code == 200
        assert self.client.get(operations_url).status_code == 200

    def test_unknown_company_fail(self):
        response = self.client.get(report_url(999_999))

        assert response.status_code == 404

    def test_anonymous_user_is_sent_to_login_fail(self, client):
        response = client.get(self.url)

        assert response.status_code == 302
        assert response.url.startswith(reverse("admin:login"))


class TestCompanyBalanceDetails:
    @pytest.fixture(autouse=True)
    def setup(self, admin_session, admin_client, company):
        """`admin_session` comes first: `admin_client` logs in on setup."""
        self.client = admin_client
        self.company = company

    def test_change_page_shows_where_the_balance_is_held_success(
        self,
        company_branch,
        second_company_branch,
        other_company_branch,
        car_factory,
        driver_factory,
    ):
        self.company.balance = Decimal("1000.00")
        self.company.save(update_fields=["balance"])
        for branch in (company_branch, second_company_branch, other_company_branch):
            branch.balance = Decimal("50.00")
            branch.save(update_fields=["balance"])
            driver_factory(branch=branch)
        car_factory(balance=Decimal("500.00"))
        car_factory(balance=Decimal("500.00"))
        car_factory(branch=other_company_branch, balance=Decimal("500.00"))

        response = self.client.get(change_url(self.company.id))

        assert response.status_code == 200
        assert response.context["balance_details"] == {
            "own_balance": Decimal("1000.00"),
            "branches_count": 2,
            "branches_balance": Decimal("100.00"),
            "cars_count": 2,
            "cars_balance": Decimal("1000.00"),
            "total_balance": Decimal("2100.00"),
            "branches": [
                {
                    "id": company_branch.id,
                    "name": company_branch.name,
                    "balance": Decimal("50.00"),
                    "cars_count": 2,
                    "cars_balance": Decimal("1000.00"),
                    "total_balance": Decimal("1050.00"),
                },
                {
                    "id": second_company_branch.id,
                    "name": second_company_branch.name,
                    "balance": Decimal("50.00"),
                    "cars_count": 0,
                    "cars_balance": Decimal("0.00"),
                    "total_balance": Decimal("50.00"),
                },
            ],
        }
        html = response.content.decode()
        assert 'id="balance-details"' in html
        assert "2,100.00" in html
        assert (
            reverse("admin:companies_companybranch_change", args=[company_branch.id])
            in html
        )

    def test_company_without_branches_shows_its_own_balance_success(
        self, other_company
    ):
        response = self.client.get(change_url(other_company.id))

        details = response.context["balance_details"]
        assert details["total_balance"] == other_company.balance
        assert details["branches"] == []
        assert "Balance by branch" not in response.content.decode()

    def test_add_page_has_no_balance_details_success(self):
        response = self.client.get(reverse("admin:companies_company_add"))

        assert response.status_code == 200
        assert 'id="balance-details"' not in response.content.decode()
