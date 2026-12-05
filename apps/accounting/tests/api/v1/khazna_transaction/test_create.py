import pytest
from rest_framework import status

from apps.accounting.models import KhaznaTransaction

from .helpers import COMPANY_AND_STATION_USERS, DASHBOARD_USERS, transaction_list_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestKhaznaTransactionCreate:
    """The base endpoint is read-only: transactions are created through the
    company and station endpoints, which move the balance."""

    @pytest.fixture(autouse=True)
    def setup(self, admin_user):
        self.url = transaction_list_url()
        self.payload = {
            "amount": "1000000.00",
            "reference_code": "NEWREF001",
            "status": KhaznaTransaction.TransactionStatus.APPROVED,
            "is_incoming": False,
            "created_by": admin_user.id,
        }

    def test_create_unauthenticated_fail(self, api_client):
        response = api_client.post(self.url, self.payload, format="json")

        assert response.status_code == status.HTTP_401_UNAUTHORIZED
        assert not KhaznaTransaction.objects.exists()

    @pytest.mark.parametrize("user", DASHBOARD_USERS)
    def test_create_dashboard_user_not_allowed_fail(self, role_client, user):
        response = role_client(user).post(self.url, self.payload, format="json")

        assert response.status_code == status.HTTP_405_METHOD_NOT_ALLOWED
        assert not KhaznaTransaction.objects.exists()

    @pytest.mark.parametrize("user", COMPANY_AND_STATION_USERS)
    def test_create_company_or_station_user_fail(self, role_client, user):
        response = role_client(user).post(self.url, self.payload, format="json")

        assert response.status_code == status.HTTP_403_FORBIDDEN
        assert not KhaznaTransaction.objects.exists()
