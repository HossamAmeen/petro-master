from decimal import Decimal

import pytest
from rest_framework import status

from apps.accounting.models import CompanyKhaznaTransaction
from apps.notifications.models import Notification

from .helpers import company_transaction_list_url, create_payload

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestCompanyKhaznaTransactionCreate:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, admin_user, company, company_branch):
        self.auth_client = auth_client
        self.admin = admin_user
        self.admin_client = auth_client(admin_user)
        self.company = company
        self.company_branch = company_branch
        self.url = company_transaction_list_url()

    def create(self, client=None, payload=None, **overrides):
        if payload is None:
            payload = create_payload(self.company, self.company_branch, **overrides)
        return (client or self.admin_client).post(self.url, payload, format="json")

    def set_branch_balance(self, amount):
        self.company_branch.balance = Decimal(amount)
        self.company_branch.save(update_fields=["balance"])

    def test_create_unauthenticated_fail(self, api_client):
        response = self.create(client=api_client)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_create_station_role_forbidden_fail(self, station_worker, branch):
        client = self.auth_client(station_worker, station_id=branch.station_id)

        response = self.create(client=client)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_create_dashboard_user_success(self):
        response = self.create()

        assert response.status_code == status.HTTP_201_CREATED
        tx = CompanyKhaznaTransaction.objects.get(id=response.data["id"])
        assert tx.company_id == self.company.id
        assert tx.company_branch_id == self.company_branch.id

    @pytest.mark.parametrize("role", ["company_owner", "company_branch_manager"])
    def test_create_company_role_fail(self, role, role_client):
        response = self.create(client=role_client(role))

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not CompanyKhaznaTransaction.objects.exists()

    def test_create_approved_for_other_company_by_company_owner_fail(
        self, role_client, other_company, other_company_branch
    ):
        """A company owner must not credit another company's branch."""
        client = role_client("company_owner")

        response = self.create(
            client=client,
            payload=create_payload(
                other_company,
                other_company_branch,
                amount="1000000.00",
                status="approved",
                is_incoming=False,
            ),
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not CompanyKhaznaTransaction.objects.exists()
        other_company_branch.refresh_from_db()
        assert other_company_branch.balance == Decimal("0.00")

    @pytest.mark.parametrize("amount", ["0", "0.00", "-5.00"])
    def test_create_non_positive_amount_fail(self, amount):
        self.set_branch_balance("100.00")

        response = self.create(status="approved", is_incoming=False, amount=amount)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["errors"][0]["field"] == "amount"
        assert not CompanyKhaznaTransaction.objects.exists()
        self.company_branch.refresh_from_db()
        assert self.company_branch.balance == Decimal("100.00")

    def test_create_smallest_amount_success(self):
        response = self.create(amount="0.01")

        assert response.status_code == status.HTTP_201_CREATED
        tx = CompanyKhaznaTransaction.objects.get(id=response.data["id"])
        assert tx.amount == Decimal("0.01")

    def test_create_missing_company_branch_fail(self):
        """`company_branch` is redeclared with `required=True` on the create
        serializer even though the model field allows null, so branch-less
        (company-level) charges cannot be created through this endpoint."""
        payload = create_payload(self.company, self.company_branch)
        payload.pop("company_branch")

        response = self.create(payload=payload)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["errors"][0]["field"] == "company_branch"

    def test_create_company_branch_mismatch_fail(self, other_company_branch):
        response = self.create(
            payload=create_payload(self.company, other_company_branch)
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["message"] == "الشركة غير مطابقة للفرع"

    def test_create_missing_amount_fail(self):
        payload = create_payload(self.company, self.company_branch)
        payload.pop("amount")

        response = self.create(payload=payload)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["errors"][0]["field"] == "amount"

    def test_create_ignores_client_supplied_reference_code_success(self):
        response = self.create(reference_code="CLIENT-SET")

        assert response.status_code == status.HTTP_201_CREATED
        tx = CompanyKhaznaTransaction.objects.get(id=response.data["id"])
        assert tx.reference_code != "CLIENT-SET"

    def test_create_ignores_client_supplied_created_by_success(self, finance_user):
        response = self.create(created_by=finance_user.id)

        assert response.status_code == status.HTTP_201_CREATED
        tx = CompanyKhaznaTransaction.objects.get(id=response.data["id"])
        assert tx.created_by_id == self.admin.id

    def test_create_pending_does_not_touch_balance_or_notify_success(self):
        self.set_branch_balance("100.00")
        notifications_before = Notification.objects.count()

        response = self.create(status="pending", amount="10.00")

        assert response.status_code == status.HTTP_201_CREATED
        self.company_branch.refresh_from_db()
        assert self.company_branch.balance == Decimal("100.00")
        assert Notification.objects.count() == notifications_before

    def test_create_approved_deducts_branch_balance_and_notifies_manager_success(
        self, company_branch_manager
    ):
        self.set_branch_balance("100.00")

        response = self.create(status="approved", is_incoming=True, amount="30.00")

        assert response.status_code == status.HTTP_201_CREATED
        self.company_branch.refresh_from_db()
        assert self.company_branch.balance == Decimal("70.00")
        notification = Notification.objects.get(user_id=company_branch_manager.id)
        assert notification.type == Notification.NotificationType.MONEY
        assert self.company_branch.name in notification.title

    def test_create_approved_outgoing_credits_branch_balance_success(self):
        self.set_branch_balance("100.00")

        response = self.create(status="approved", is_incoming=False, amount="30.00")

        assert response.status_code == status.HTTP_201_CREATED
        self.company_branch.refresh_from_db()
        assert self.company_branch.balance == Decimal("130.00")

    def test_create_finance_success(self, finance_user):
        response = self.create(client=self.auth_client(finance_user))

        assert response.status_code == status.HTTP_201_CREATED
        tx = CompanyKhaznaTransaction.objects.get(id=response.data["id"])
        assert tx.created_by_id == finance_user.id

    def test_create_customer_support_fail(self, customer_support_user):
        self.set_branch_balance("100.00")
        client = self.auth_client(customer_support_user)

        response = self.create(client=client, status="approved", amount="40.00")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not CompanyKhaznaTransaction.objects.exists()
        self.company_branch.refresh_from_db()
        assert self.company_branch.balance == Decimal("100.00")
        assert not Notification.objects.exists()
