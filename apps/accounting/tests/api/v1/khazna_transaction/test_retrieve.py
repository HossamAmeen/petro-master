import pytest
from rest_framework import status

from .helpers import COMPANY_AND_STATION_USERS, DASHBOARD_USERS, transaction_detail_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


class TestKhaznaTransactionRetrieve:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, admin_user, khazna_transaction_factory):
        self.admin_client = auth_client(admin_user)
        self.create_transaction = khazna_transaction_factory

    def test_retrieve_unauthenticated_fail(self, api_client):
        tx = self.create_transaction()

        response = api_client.get(transaction_detail_url(tx.id))

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_retrieve_not_found_fail(self):
        response = self.admin_client.get(transaction_detail_url(999999))

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_retrieve_dashboard_user_success(self):
        tx = self.create_transaction(description="a note")

        response = self.admin_client.get(transaction_detail_url(tx.id))

        assert response.status_code == status.HTTP_200_OK
        assert response.data["id"] == tx.id
        assert response.data["amount"] == str(tx.amount)
        assert response.data["reference_code"] == tx.reference_code
        assert response.data["description"] == "a note"
        assert response.data["created_by"] == tx.created_by_id

    @pytest.mark.parametrize("user", DASHBOARD_USERS)
    def test_retrieve_each_dashboard_role_success(self, role_client, user):
        tx = self.create_transaction()

        response = role_client(user).get(transaction_detail_url(tx.id))

        assert response.status_code == status.HTTP_200_OK
        assert response.data["id"] == tx.id

    @pytest.mark.parametrize("user", COMPANY_AND_STATION_USERS)
    def test_retrieve_company_or_station_user_fail(self, role_client, user):
        tx = self.create_transaction()

        response = role_client(user).get(transaction_detail_url(tx.id))

        assert response.status_code == status.HTTP_403_FORBIDDEN
