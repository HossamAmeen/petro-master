import pytest
from django.urls import reverse
from rest_framework import status

from apps.companies.tests.api.v1.car_operation.helpers import (
    operation_detail_url,
    operation_list_url,
)

pytestmark = [pytest.mark.api, pytest.mark.django_db]


@pytest.fixture
def operations(car_operation_factory):
    """An operation and its clone."""
    source = car_operation_factory()
    return source, car_operation_factory(cloned_from=source)


@pytest.mark.parametrize("url_name, key", [("home", "car_operations"), ("list", None)])
def test_company_owner_sees_which_operation_is_a_clone(
    url_name, key, auth_client, company_owner, company, operations
):
    source, clone = operations
    url = reverse("company-home") if url_name == "home" else operation_list_url()

    response = auth_client(company_owner, company_id=company.id).get(url)

    assert response.status_code == status.HTTP_200_OK
    rows = response.json()[key or "results"]
    assert {row["id"]: row["is_cloned"] for row in rows} == {
        source.id: False,
        clone.id: True,
    }


def test_operation_detail_sends_is_cloned(
    auth_client, company_owner, company, operations
):
    client = auth_client(company_owner, company_id=company.id)

    flags = [
        client.get(operation_detail_url(op.id)).json()["is_cloned"] for op in operations
    ]

    assert flags == [False, True]
