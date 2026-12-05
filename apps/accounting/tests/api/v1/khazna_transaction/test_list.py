import pytest
from rest_framework import status

from .helpers import COMPANY_AND_STATION_USERS, DASHBOARD_USERS, transaction_list_url

pytestmark = [pytest.mark.api, pytest.mark.django_db]


def returned_ids(response):
    return {row["id"] for row in response.data["results"]}


class TestKhaznaTransactionList:
    """`KhaznaTransactionViewSet` lists every company and station transaction,
    unscoped, so only dashboard users may read it."""

    @pytest.fixture(autouse=True)
    def setup(self, auth_client, admin_user, khazna_transaction_factory):
        self.admin_client = auth_client(admin_user)
        self.create_transaction = khazna_transaction_factory
        self.url = transaction_list_url()

    def test_list_unauthenticated_fail(self, api_client):
        response = api_client.get(self.url)

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @pytest.mark.parametrize("user", DASHBOARD_USERS)
    def test_list_dashboard_user_success(self, role_client, user):
        tx = self.create_transaction()

        response = role_client(user).get(self.url)

        assert response.status_code == status.HTTP_200_OK
        assert tx.id in returned_ids(response)

    @pytest.mark.parametrize("user", COMPANY_AND_STATION_USERS)
    def test_list_company_or_station_user_fail(self, role_client, user):
        self.create_transaction()

        response = role_client(user).get(self.url)

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_list_includes_rows_created_via_company_and_station_transactions_success(
        self, company_transaction_factory, station_transaction_factory
    ):
        company_tx = company_transaction_factory()
        station_tx = station_transaction_factory()

        response = self.admin_client.get(self.url)

        ids = returned_ids(response)
        assert company_tx.id in ids
        assert station_tx.id in ids
        # The base serializer only exposes base-model fields.
        row = next(
            row for row in response.data["results"] if row["id"] == company_tx.id
        )
        assert "company" not in row
        assert "company_branch" not in row
