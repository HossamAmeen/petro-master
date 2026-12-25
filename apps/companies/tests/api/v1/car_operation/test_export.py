import os
import re
from urllib.parse import parse_qs, urlparse

import pytest
from django.conf import settings
from openpyxl import load_workbook
from rest_framework import status

from apps.companies.models.company_models import Car
from apps.companies.models.operation_model import CarOperation
from apps.companies.tests.api.v1.car_operation.helpers import (
    operation_download_url,
    operation_export_url,
)
from apps.notifications.models import Notification

pytestmark = [pytest.mark.api, pytest.mark.django_db]

DATE_RANGE = {"date_from": "2000-01-01", "date_to": "2100-01-01"}
EXPORT_NAME = re.compile(r"export_[0-9]{8}_[0-9]{6}_[0-9a-f]{16}\.xlsx")


@pytest.fixture
def export_media_root(settings, tmp_path):
    settings.MEDIA_ROOT = str(tmp_path)
    return tmp_path


class TestCarOperationExport:

    def test_export_without_authentication_fail(self, api_client):
        response = api_client.get(operation_export_url())

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    @pytest.mark.parametrize(
        "role_fixture",
        ["admin_user", "station_worker", "station_owner", "finance_user"],
    )
    def test_export_forbidden_role_fail(
        self, role_fixture, request, auth_client, company, station
    ):
        user = request.getfixturevalue(role_fixture)
        client_kwargs = {}
        if role_fixture in {"station_worker", "station_owner"}:
            client_kwargs["station_id"] = station.id

        response = auth_client(user, **client_kwargs).get(operation_export_url())

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_export_without_completed_operations_fail(
        self, auth_client, company_owner, company, car_operation_factory
    ):
        car_operation_factory(status=CarOperation.OperationStatus.PENDING)

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(), DATE_RANGE
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "لا توجد بيانات للاستخراج" in response.data["message"]

    def test_export_as_company_owner_success(
        self,
        auth_client,
        company_owner,
        company,
        car_operation_factory,
        export_media_root,
    ):
        operation = car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(), DATE_RANGE
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["message"] == (
            "يتم الان استخراج العمليات وسوف يتم ارسال اليك اشعار لك لتحميل الملف بعد الانتهاء"
        )
        assert response.data["query_param"] == {
            "car": None,
            "balance_source": None,
            "date_from": DATE_RANGE["date_from"],
            "date_to": DATE_RANGE["date_to"],
        }
        download_url = response.data["download_url"]
        assert "/api/v1/companies/car-operations/download-excel/?file=" in download_url
        filename = parse_qs(urlparse(download_url).query)["file"][0]
        assert EXPORT_NAME.fullmatch(filename)
        assert os.path.exists(
            os.path.join(
                settings.MEDIA_ROOT, "excel_exports", str(company_owner.id), filename
            )
        )
        notification = Notification.objects.get(
            user_id=company_owner.id, type=Notification.NotificationType.GENERAL
        )
        assert notification.title == "يتم الان استخراج العمليات"
        assert notification.url == download_url
        assert operation.id

    def test_export_as_branch_manager_only_managed_branch_success(
        self,
        auth_client,
        company_branch_manager,
        company,
        car_factory,
        driver_factory,
        second_company_branch,
        car_operation_factory,
        export_media_root,
    ):
        managed = car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)
        car_operation_factory(
            status=CarOperation.OperationStatus.COMPLETED,
            car=car_factory(branch=second_company_branch),
            driver=driver_factory(branch=second_company_branch),
        )

        response = auth_client(company_branch_manager, company_id=company.id).get(
            operation_export_url(), DATE_RANGE
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert managed.id
        assert os.listdir(
            os.path.join(
                settings.MEDIA_ROOT, "excel_exports", str(company_branch_manager.id)
            )
        )

    def test_export_filter_by_car_success(
        self,
        auth_client,
        company_owner,
        company,
        car_factory,
        driver_factory,
        car_operation_factory,
        export_media_root,
    ):
        matching = car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)
        car_operation_factory(
            status=CarOperation.OperationStatus.COMPLETED,
            car=car_factory(),
            driver=driver_factory(),
        )

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(),
            {**DATE_RANGE, "car": matching.car_id},
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["query_param"]["car"] == str(matching.car_id)

    def exported_car_labels(self, user, response):
        filename = parse_qs(urlparse(response.data["download_url"]).query)["file"][0]
        workbook = load_workbook(
            os.path.join(settings.MEDIA_ROOT, "excel_exports", str(user.id), filename)
        )
        # each car section starts with a row ending in "العربية"
        return {
            row[5]
            for row in workbook.active.iter_rows(values_only=True)
            if row[-1] == "العربية"
        }

    def operation_paid_by(self, car_operation_factory, car, driver, balance_source):
        operation = car_operation_factory(
            status=CarOperation.OperationStatus.COMPLETED, car=car, driver=driver
        )
        CarOperation.objects.filter(pk=operation.pk).update(
            balance_source=balance_source
        )
        return operation

    @pytest.mark.parametrize("balance_source", Car.BalanceSource.values)
    def test_export_filter_by_balance_source_success(
        self,
        balance_source,
        auth_client,
        company_owner,
        company,
        car_factory,
        driver_factory,
        car_operation_factory,
        export_media_root,
    ):
        cars = {}
        for source in Car.BalanceSource.values:
            car = car_factory()
            self.operation_paid_by(car_operation_factory, car, driver_factory(), source)
            cars[source] = car

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(),
            {**DATE_RANGE, "balance_source": balance_source},
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        assert response.data["query_param"]["balance_source"] == balance_source
        assert self.exported_car_labels(company_owner, response) == {
            str(cars[balance_source])
        }

    def test_export_filter_by_balance_source_keeps_only_matching_rows_success(
        self,
        auth_client,
        company_owner,
        company,
        company_car,
        company_driver,
        car_operation_factory,
        export_media_root,
    ):
        self.operation_paid_by(
            car_operation_factory, company_car, company_driver, "car"
        )
        branch_paid = self.operation_paid_by(
            car_operation_factory, company_car, company_driver, "branch"
        )

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(), {**DATE_RANGE, "balance_source": "branch"}
        )

        assert response.status_code == status.HTTP_200_OK, response.data
        filename = parse_qs(urlparse(response.data["download_url"]).query)["file"][0]
        rows = list(
            load_workbook(
                os.path.join(
                    settings.MEDIA_ROOT,
                    "excel_exports",
                    str(company_owner.id),
                    filename,
                )
            ).active.iter_rows(values_only=True)
        )
        # car row, header, one operation, total
        assert len(rows) == 4
        assert rows[-1][0] == f"{branch_paid.company_cost} جنيه"

    def test_export_filter_by_balance_source_without_matches_fail(
        self,
        auth_client,
        company_owner,
        company,
        car_operation_factory,
        export_media_root,
    ):
        car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(), {**DATE_RANGE, "balance_source": "company"}
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "لا توجد بيانات للاستخراج" in response.data["message"]

    @pytest.mark.parametrize("balance_source", ["khazna", "car,company"])
    def test_export_invalid_balance_source_fail(
        self,
        balance_source,
        auth_client,
        company_owner,
        company,
        car_operation_factory,
        export_media_root,
    ):
        car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(), {**DATE_RANGE, "balance_source": balance_source}
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["message"] == "مصدر الرصيد غير صحيح"

    def test_export_invalid_date_from_fail(
        self, auth_client, company_owner, company, car_operation_factory
    ):
        car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(),
            {"date_from": "26-08-2026", "date_to": "2026-08-27"},
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["message"] == "Invalid date from format"

    def test_export_no_data_for_date_range_fail(
        self, auth_client, company_owner, company, car_operation_factory
    ):
        car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(),
            {"date_from": "1999-01-01", "date_to": "1999-01-02"},
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "لا توجد بيانات للاستخراج" in response.data["message"]

    def test_export_without_company_claim_fail(self, auth_client, company_owner):
        response = auth_client(company_owner).get(operation_export_url(), DATE_RANGE)

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert "Branches are required" in response.data["message"]

    def test_download_excel_without_authentication_fail(self, api_client):
        response = api_client.get(operation_download_url(), {"file": "export.xlsx"})

        assert response.status_code == status.HTTP_401_UNAUTHORIZED

    def test_download_excel_forbidden_role_fail(self, auth_client, admin_user):
        response = auth_client(admin_user).get(
            operation_download_url(), {"file": "export.xlsx"}
        )

        assert response.status_code == status.HTTP_403_FORBIDDEN

    def test_download_excel_missing_file_param_fail(
        self, auth_client, company_owner, company
    ):
        response = auth_client(company_owner, company_id=company.id).get(
            operation_download_url()
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_download_excel_unknown_file_fail(
        self, auth_client, company_owner, company
    ):
        response = auth_client(company_owner, company_id=company.id).get(
            operation_download_url(),
            {"file": "missing.xlsx"},
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_download_excel_after_export_success(
        self,
        auth_client,
        company_owner,
        company,
        car_operation_factory,
        export_media_root,
    ):
        car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)
        export_response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(), DATE_RANGE
        )
        filename = parse_qs(urlparse(export_response.data["download_url"]).query)[
            "file"
        ][0]

        response = auth_client(company_owner, company_id=company.id).get(
            operation_download_url(),
            {"file": filename},
        )

        assert response.status_code == status.HTTP_200_OK
        assert response["Content-Disposition"] == f'attachment; filename="{filename}"'
        assert response.getvalue()


class TestCarOperationExportDateRange:
    @pytest.mark.parametrize(
        "params",
        [{}, {"date_from": "", "date_to": ""}],
    )
    def test_export_without_any_date_fail(
        self,
        params,
        auth_client,
        company_owner,
        company,
        car_operation_factory,
        export_media_root,
    ):
        car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(), params
        )

        assert response.status_code == status.HTTP_400_BAD_REQUEST
        assert response.data["code"] == "date_range_required"
        assert not Notification.objects.filter(user_id=company_owner.id).exists()
        assert not os.path.exists(os.path.join(settings.MEDIA_ROOT, "excel_exports"))

    @pytest.mark.parametrize(
        "params",
        [{"date_from": "2000-01-01"}, {"date_to": "2100-01-01"}],
    )
    def test_export_with_one_sided_date_range_success(
        self,
        params,
        auth_client,
        company_owner,
        company,
        car_operation_factory,
        export_media_root,
    ):
        car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)

        response = auth_client(company_owner, company_id=company.id).get(
            operation_export_url(), params
        )

        assert response.status_code == status.HTTP_200_OK, response.data


class TestCarOperationExportFileAccess:
    """A download serves only an export the requester made, by its exact name."""

    @pytest.fixture(autouse=True)
    def setup(
        self,
        settings,
        tmp_path,
        auth_client,
        company_owner,
        company,
        car_operation_factory,
    ):
        settings.MEDIA_ROOT = str(tmp_path / "media")
        # Outside MEDIA_ROOT, where a name with "../" or an absolute path reaches.
        self.secret = tmp_path / "secret.txt"
        self.secret.write_text("SECRET_KEY=leaked")
        car_operation_factory(status=CarOperation.OperationStatus.COMPLETED)
        self.owner = company_owner
        self.client = auth_client(company_owner, company_id=company.id)
        export_response = self.client.get(operation_export_url(), DATE_RANGE)
        self.filename = parse_qs(urlparse(export_response.data["download_url"]).query)[
            "file"
        ][0]

    @pytest.mark.parametrize(
        "name", ["../../secret.txt", "../../../secret.txt", "{secret}"]
    )
    def test_download_excel_path_outside_exports_fail(self, name):
        response = self.client.get(
            operation_download_url(), {"file": name.format(secret=self.secret)}
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_download_excel_unknown_export_name_fail(self):
        response = self.client.get(
            operation_download_url(),
            {"file": "export_20000101_000000_0123456789abcdef.xlsx"},
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    @pytest.mark.parametrize(
        "user_fixture", ["company_branch_manager", "other_company_owner"]
    )
    @pytest.mark.parametrize("name", ["{filename}", "../{owner_id}/{filename}"])
    def test_download_excel_another_users_export_fail(
        self, user_fixture, name, role_client
    ):
        response = role_client(user_fixture).get(
            operation_download_url(),
            {"file": name.format(filename=self.filename, owner_id=self.owner.id)},
        )

        assert response.status_code == status.HTTP_404_NOT_FOUND

    def test_export_twice_keeps_both_files_success(self):
        response = self.client.get(operation_export_url(), DATE_RANGE)

        second = parse_qs(urlparse(response.data["download_url"]).query)["file"][0]
        assert second != self.filename
        assert sorted(
            os.listdir(
                os.path.join(settings.MEDIA_ROOT, "excel_exports", str(self.owner.id))
            )
        ) == sorted([self.filename, second])
