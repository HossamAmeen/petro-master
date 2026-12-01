from decimal import Decimal

import pytest
from django.urls import reverse
from rest_framework import status

from apps.accounting.models import CompanyKhaznaTransaction
from apps.companies.models.company_cash_models import CompanyCashRequest
from apps.companies.models.operation_model import CarOperation

pytestmark = [pytest.mark.api, pytest.mark.django_db]

APPROVED = CompanyKhaznaTransaction.TransactionStatus.APPROVED
PENDING = CompanyKhaznaTransaction.TransactionStatus.PENDING
DECLINED = CompanyKhaznaTransaction.TransactionStatus.DECLINED


def balance_check_url(company_id):
    return reverse("companies-balance-check", args=[company_id])


class TestCompanyBalanceCheck:

    def test_balance_check_without_authentication_fail(self, api_client, company):
        response = api_client.get(balance_check_url(company.id))

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @pytest.mark.parametrize("role_fixture", ["station_owner", "station_worker"])
    def test_balance_check_station_role_fail(
        self, role_fixture, request, auth_client, company, station
    ):
        user = request.getfixturevalue(role_fixture)

        response = auth_client(user, station_id=station.id).get(
            balance_check_url(company.id)
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_balance_check_other_company_owner_fail(
        self, auth_client, company_owner, company, other_company
    ):
        response = auth_client(company_owner, company_id=company.id).get(
            balance_check_url(other_company.id)
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert response.data["code"] == "forbidden_company"

    def test_balance_check_own_company_owner_success(
        self, auth_client, company_owner, company
    ):
        response = auth_client(company_owner, company_id=company.id).get(
            balance_check_url(company.id)
        )

        assert response.status_code == status.HTTP_200_OK
        assert response.data["company"]["id"] == company.id

    @pytest.mark.parametrize(
        "role_fixture", ["admin_user", "finance_user", "customer_support_user"]
    )
    def test_balance_check_dashboard_roles_success(
        self, role_fixture, request, auth_client, company
    ):
        user = request.getfixturevalue(role_fixture)

        response = auth_client(user).get(balance_check_url(company.id))

        assert response.status_code == status.HTTP_200_OK
        assert response.data["company"]["name"] == company.name

    def test_balance_check_post_not_allowed_fail(
        self, auth_client, admin_user, company
    ):
        response = auth_client(admin_user).post(balance_check_url(company.id))

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED

    def test_balance_check_unknown_company_fail(self, auth_client, admin_user):
        response = auth_client(admin_user).get(balance_check_url(999_999))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_balance_check_empty_company_success(
        self, auth_client, admin_user, company
    ):
        response = auth_client(admin_user).get(balance_check_url(company.id))

        assert response.status_code == status.HTTP_200_OK
        balances = response.data["balances"]
        assert balances["company_balance"] == Decimal("0.00")
        assert balances["branches_balance"] == Decimal("0.00")
        assert balances["cars_balance"] == Decimal("0.00")
        assert balances["total_balance"] == Decimal("0.00")
        assert balances["branches_count"] == 0
        assert balances["cars_count"] == 0
        assert response.data["transactions"]["count"] == 0
        assert response.data["operations"]["count"] == 0
        assert response.data["cash_requests"]["count"] == 0
        assert response.data["branches"] == []
        assert response.data["reconciliation"] == {
            "expected_balance": Decimal("0.00"),
            "actual_balance": Decimal("0.00"),
            "difference": Decimal("0.00"),
            "is_balanced": True,
        }

    def test_balance_check_balanced_company_success(
        self, auth_client, admin_user, company, company_transaction_factory
    ):
        company.balance = Decimal("1000.00")
        company.save(update_fields=["balance"])
        company_transaction_factory(
            amount=Decimal("1000.00"), is_incoming=False, is_internal=False
        )

        response = auth_client(admin_user).get(balance_check_url(company.id))

        assert response.status_code == status.HTTP_200_OK
        assert response.data["transactions"]["deposits"] == Decimal("1000.00")
        assert response.data["reconciliation"] == {
            "expected_balance": Decimal("1000.00"),
            "actual_balance": Decimal("1000.00"),
            "difference": Decimal("0.00"),
            "is_balanced": True,
        }

    def test_balance_check_aggregates_every_movement_success(
        self,
        auth_client,
        admin_user,
        company,
        company_branch,
        second_company_branch,
        other_company_branch,
        car_factory,
        driver_factory,
        car_operation_factory,
        cash_request_factory,
        company_transaction_factory,
        other_company,
    ):
        company.balance = Decimal("100.00")
        company.save(update_fields=["balance"])
        company_branch.balance = Decimal("40.00")
        company_branch.save(update_fields=["balance"])
        second_company_branch.balance = Decimal("60.00")
        second_company_branch.save(update_fields=["balance"])
        other_company_branch.balance = Decimal("999.00")
        other_company_branch.save(update_fields=["balance"])

        # `car_operation_factory` brings in `company_car` with a 0.00 balance.
        car_factory(balance=Decimal("25.00"))
        car_factory(branch=second_company_branch, balance=Decimal("15.00"))
        other_car = car_factory(branch=other_company_branch, balance=Decimal("500.00"))

        company_transaction_factory(
            amount=Decimal("1000.00"), is_incoming=False, is_internal=False
        )
        company_transaction_factory(
            amount=Decimal("100.00"), is_incoming=True, is_internal=False
        )
        company_transaction_factory(
            amount=Decimal("50.00"),
            status=PENDING,
            is_incoming=False,
            is_internal=False,
        )
        company_transaction_factory(
            amount=Decimal("70.00"),
            status=DECLINED,
            is_incoming=False,
            is_internal=False,
        )
        company_transaction_factory(
            amount=Decimal("30.00"), is_incoming=False, is_internal=True
        )
        company_transaction_factory(
            amount=Decimal("999.00"),
            company=other_company,
            company_branch=other_company_branch,
            is_incoming=False,
            is_internal=False,
        )

        car_operation_factory(
            company_cost=Decimal("100.00"),
            station_cost=Decimal("90.00"),
            profits=Decimal("10.00"),
            status=CarOperation.OperationStatus.COMPLETED,
        )
        car_operation_factory(
            company_cost=Decimal("60.00"),
            station_cost=Decimal("50.00"),
            profits=Decimal("10.00"),
            status=CarOperation.OperationStatus.PENDING,
        )
        car_operation_factory(car=other_car, company_cost=Decimal("777.00"))

        company_driver = driver_factory()
        cash_request_factory(
            company=company, driver=company_driver, amount=Decimal("50.00")
        )
        cash_request_factory(
            company=company,
            driver=company_driver,
            amount=Decimal("20.00"),
            status=CompanyCashRequest.Status.REJECTED,
        )
        cash_request_factory(
            company=other_company,
            driver=driver_factory(branch=other_company_branch),
            amount=Decimal("300.00"),
        )

        response = auth_client(admin_user).get(balance_check_url(company.id))

        assert response.status_code == status.HTTP_200_OK
        balances = response.data["balances"]
        assert balances["company_balance"] == Decimal("100.00")
        assert balances["branches_balance"] == Decimal("100.00")
        assert balances["cars_balance"] == Decimal("40.00")
        assert balances["total_balance"] == Decimal("240.00")
        assert balances["branches_count"] == 2
        assert balances["cars_count"] == 3

        transactions = response.data["transactions"]
        assert transactions["count"] == 5
        assert transactions["deposits"] == Decimal("1000.00")
        assert transactions["deposits_count"] == 1
        assert transactions["withdrawals"] == Decimal("100.00")
        assert transactions["withdrawals_count"] == 1
        assert transactions["net_deposits"] == Decimal("900.00")
        assert transactions["pending_amount"] == Decimal("50.00")
        assert transactions["pending_count"] == 1
        assert transactions["declined_amount"] == Decimal("70.00")
        assert transactions["declined_count"] == 1
        assert transactions["internal_amount"] == Decimal("30.00")
        assert transactions["internal_count"] == 1

        operations = response.data["operations"]
        assert operations["count"] == 2
        assert operations["total_company_cost"] == Decimal("160.00")
        assert operations["total_station_cost"] == Decimal("140.00")
        assert operations["total_profits"] == Decimal("20.00")
        assert operations["by_status"] == [
            {
                "status": CarOperation.OperationStatus.COMPLETED,
                "count": 1,
                "company_cost": Decimal("100.00"),
            },
            {
                "status": CarOperation.OperationStatus.PENDING,
                "count": 1,
                "company_cost": Decimal("60.00"),
            },
        ]

        cash_requests = response.data["cash_requests"]
        assert cash_requests["count"] == 2
        assert cash_requests["total_amount"] == Decimal("70.00")
        assert cash_requests["spent_company_cost"] == Decimal("50.00")
        assert cash_requests["spent_count"] == 1
        assert cash_requests["in_progress_amount"] == Decimal("50.00")
        assert cash_requests["in_progress_count"] == 1

        assert response.data["reconciliation"] == {
            "expected_balance": Decimal("690.00"),
            "actual_balance": Decimal("240.00"),
            "difference": Decimal("-450.00"),
            "is_balanced": False,
        }

        branches = response.data["branches"]
        assert [branch["id"] for branch in branches] == [
            company_branch.id,
            second_company_branch.id,
        ]
        assert branches[0] == {
            "id": company_branch.id,
            "name": company_branch.name,
            "balance": Decimal("40.00"),
            "cars_count": 2,
            "cars_balance": Decimal("25.00"),
            "total_balance": Decimal("65.00"),
        }
        assert branches[1] == {
            "id": second_company_branch.id,
            "name": second_company_branch.name,
            "balance": Decimal("60.00"),
            "cars_count": 1,
            "cars_balance": Decimal("15.00"),
            "total_balance": Decimal("75.00"),
        }
