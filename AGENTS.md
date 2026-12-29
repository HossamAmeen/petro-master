# Petro Master Backend Guide

Django 4.2 + DRF API for a petroleum fleet platform. Money moves between companies (branches, cars, drivers) and stations (branches, workers). The Vue client lives in `../frontend` and has its own `AGENTS.md`.

## Project map

| Path | Contents |
|---|---|
| `config/` | `settings.py`, `settings_test.py` (SQLite in memory, locmem cache/email, inline tasks), `urls.py`, `celery.py` |
| `apps/companies/`, `apps/stations/`, `apps/accounting/` | Domain apps; API in `api/v1/` (some station serializers are in `apps/stations/api/station_serializers/`) |
| `apps/users/`, `apps/auth/`, `apps/geo/`, `apps/notifications/` | API in `v1/` |
| `apps/shared/` | Permissions, role constants, exceptions, pagination, mixins, throttles, task runner, SMS, Drive upload. Not an installed app |
| `apps/utilities/` | `AbstractBaseModel` (timestamps + `created_by`/`updated_by`) and common serializers |
| `configrations/` | Public site settings, sliders, contact-us, dashboard statistics, company snapshots (the spelling is intentional) |
| `tests/features/` | End-to-end business scenarios |
| `templates/`, `deploy/`, `docker/`, `scripts/` | Admin templates, systemd/ops scripts, Docker stacks, backup and Drive-token scripts |

URL prefixes (`config/urls.py`): `/admin/`, `/api/v1/{auth,users,companies,stations,accounting,notifications,geo,configrations}/`, `/api/v2/stations/` (gas and other operations only), schema at `/api/schema/` (`swagger-ui/`, `redoc/`) and `/swagger/`.

## Runtime and settings

- PostgreSQL, Redis (cache **and** sessions), optional Celery. Settings read `.env`; see `.env_example`. `TIME_ZONE` is `Africa/Cairo`.
- `make run`, `make migrate`, `make makemigrations`, `make shell`, `make worker`.
- JWT only (`simplejwt`): access lifetime defaults to 60 minutes, refresh to 10 minutes, unless `.env` overrides them.
- Pagination is `limit`/`offset` (default limit 10); `?no_paginate=true` returns everything as `{"results": [...]}`.
- Errors go through `apps/shared/exceptions.py`; raise `CustomValidationError`. Validation errors are shaped `{"code", "message", "errors"}`.
- Login endpoints are throttled per IP (`LOGIN_THROTTLE_RATE`, default `10/min`; set `NUM_PROXIES` behind a proxy). Contact-us is 5/minute.
- SMS is sent only when `ENVIRONMENT` is exactly `PRODUCTION`. Sentry starts whenever `ENVIRONMENT` is not `local`.
- Excel exports are saved to `media/excel_exports/<user_id>/`. `EXPORT_UPLOAD_FUNCTION` (for example `apps.shared.google_drive_oauth.upload_to_drive`) also uploads them; a failed upload never breaks the export.

## Formatting

- Run `make format` on your changes and make sure `make check` passes (activate the venv first: `source venv/bin/activate && make check`). black and isort are configured in `pyproject.toml`, flake8 in `.flake8`.

## Testing

- Use `pytest` with `pytest-django`; run the suite with `venv/bin/python -m pytest` (or `make test`; `make test-features` for scenarios only). Install `requirements/dev.txt` into the venv first.
- Race-condition tests live in `tests/race/` (`race` marker). They need real row locks, so they are skipped on SQLite; `make test-race` starts a throwaway `postgres:16-alpine` container (port 55432, `config/settings_test_pg.py`, `RACE_DB_*` env overrides), runs them, and stops it. `tests/race/harness.py` `race(first, second, pause_at=(obj, "attr"))` stops the first request inside its transaction at its first call to `pause_at` (usually `Notification.objects.create`, which every money path calls after moving money and before committing), runs the second, asserts it was blocked (`second_waited`), then lets the first commit. Every race test fails on code without the locks below; check a new one the same way.
- Coverage: `make coverage` runs the whole suite with `pytest-cov`, prints a term-missing summary, writes `htmlcov/`, and fails under 80%. `make coverage-api` fails unless the API layer (`apps/*/api`, `apps/*/v1`, `apps/shared`, `apps/stations/filters.py`, `configrations`) is at 100% statement and branch coverage; mark a genuinely unreachable line with `# pragma: no cover` / `# pragma: no branch` and a comment above it saying why. Config (measured packages, omits, exclude lines) is in `pyproject.toml` under `[tool.coverage.*]`; `pytest-cov` is pinned in `requirements/dev.txt`.
- Keep shared API clients, JWT-claim helpers, and cross-domain fixtures in the root `conftest.py`.
- Keep domain-specific fixtures in that app's test `conftest.py`.
- Reuse factories from `apps/companies/factories.py`; add a factory before repeating model setup in tests.
- API tests must cover successful requests and relevant authentication, authorization, validation, and ownership boundaries.
- Wrap tests in a `Test*` class per module. Keep `pytestmark`, URL helpers, and non-test helpers at module level. Method names end in `_success` or `_fail`.
- Keep code shared by the tests in a class in a setup method on that class, not repeated in every test. Use an autouse fixture named `setup` when it needs fixtures or the database (`setup_method` cannot request fixtures); use plain `setup_method` only for fixture-free setup. Put only what most tests in the class need in it, never assert in it, and leave anything one or two tests need in those tests.
- Exercise application code against the test database. Mock only network-bound third-party adapters, such as Firebase Cloud Messaging and email/SMS providers.
- Car API tests live in `apps/companies/tests/api/v1/car/`, with one module per CRUD action plus custom-action modules (`test_update_balance.py`, `test_verify_driver.py`). Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- Reuse `car_factory`, `car_code_factory`, `car_payload_factory`, `company_car`, and `car_operation_factory` from `apps/companies/tests/conftest.py` instead of creating car graphs inside tests.
- `VerifyDriverView` tests (`test_verify_driver.py`) authenticate as a station worker via `auth_client(..., station_id=...)`. Cover petrol and non-petrol quotes, code/company/driver ownership, in-progress operations, allowed fuel days, balance, and daily petrol/diesel fueling limits.
- Driver API tests live in `apps/companies/tests/api/v1/driver/`, with one module per CRUD action. Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- Reuse `driver_factory`, `driver_payload_factory`, and `company_driver` from `apps/companies/tests/conftest.py` instead of creating driver graphs inside tests.
- Company API tests live in `apps/companies/tests/api/v1/company/`, with one module per CRUD action. Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- Reuse `company_factory`, `company_payload_factory`, `company`, and `other_company` from `apps/companies/tests/conftest.py` instead of creating company graphs inside tests.
- `CompanyViewSet` requires a company or dashboard role (`CompanyOrDashboardPermission`; customer support and finance are read-only) but is **not queryset-scoped**: a company user can list, retrieve, create, update, or delete any company. Only the `balance-check` action limits company roles to their own company (403 `forbidden_company`). Cover annotated branch/car/driver/manager counts, district/city filters, name/phone search, `no_paginate`, ignored writable-balance, PROTECT deletes when branches or owners exist, and the 400 `has_operations` rejection when any `CarOperation` (any status) belongs to the company's cars. Balance-check tests are in `test_balance_check.py`.
- Company home tests live in `apps/companies/tests/api/v1/company/test_home.py`. Reuse `car_factory`, `driver_factory`, `car_operation_factory`, `cash_request_factory`, and `company_transaction_factory`. Cover owner vs branch-manager scoping, empty companies, missing `company_id`, fuel-type and license-expiration counts, in-progress cash-request totals, and the latest-three operations/transactions windows.
- Company cash-request API tests live in `apps/companies/tests/api/v1/cash_request/`, with one module per CRUD action. Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- `MOCK_CASH_OTP` (env, default off, forced off when `ENVIRONMENT` is production/prod) is for test environments: the cash-request OTP SMS is skipped and the create response also returns `id` and `otp`. Cover both the on and off paths in `test_create.py`. Do not enable it on production.
- Reuse `cash_request_factory`, `cash_request_payload_factory`, `driver_factory`, and `company_driver` from `apps/companies/tests/conftest.py`. SMS is autouse-mocked in that package; do not hit the SMS provider.
- `CompanyCashRequestViewSet` GET is authenticated; POST/DELETE allow company and dashboard roles (not customer support or finance); PATCH is station-worker-only. Owner queryset is company-scoped; branch managers see the whole company but may cancel only requests they created; station owners/branch managers see station-linked requests; workers list their own approved rows unless `driver_code` is sent (then in-progress). `amount` is the viewer's cost (company or station), or the requested cash while that cost is still empty. Assert full list/retrieve payloads, create/approve/cancel money side effects, OTP, notifications, and khazna transactions.
- Car-operation API tests live in `apps/companies/tests/api/v1/car_operation/`, with one module per CRUD action plus `test_export.py`. Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- Reuse `car_operation_factory`, `car_operation_payload_factory`, `car_factory`, `driver_factory`, `company_car`, and `company_driver` from `apps/companies/tests/conftest.py`.
- `CarOperationViewSet` list/retrieve allow company, dashboard, and station roles; create is dashboard-only; PATCH allows company, dashboard, and station; export/download-excel are company-owner/branch-manager only. Deletion is always rejected. Owner/manager querysets are petrol/diesel only and company/managed-branch scoped. Assert full list/retrieve payloads (company list omits `profits`), create/complete money side effects, and Excel export/download.
- Company branch API tests live in `apps/companies/tests/api/v1/company_branch/`, with one module per CRUD action plus `test_assign_managers.py` and `test_update_balance.py`. Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- Reuse `company_branch_factory`, `company_branch_payload_factory`, `branch_manager_user_factory`, `company_branch`, `second_company_branch`, and `other_company_branch` from `apps/companies/tests/conftest.py` instead of creating branch graphs inside tests.
- `CompanyBranchViewSet` list allows company and dashboard roles; create is dashboard-only; `assign-managers` and `update-balance` are company-owner-only. Retrieve/update/delete only require authentication (plus the read-only block) and are queryset-scoped for owners (their company) and branch managers (assigned branches); other roles are unscoped. Cover city/company filters, `no_paginate`, annotated counts, manager replacement, and company↔branch balance transfers.
- Station API tests live in `apps/stations/tests/api/v1/` (`station`, `station_branch`, `service`, `home`, `operations`, `reports`, `gas_operation`, `other_operation`). Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- Reuse `station`, `branch`, `station_owner`, `branch_manager`, `station_worker`, `service`, `other_service`, `gas_operation`, `other_operation`, and factories from `apps/stations/tests/conftest.py`. Image helpers and cost/notification asserts live in `apps/stations/tests/helpers.py`.
- Gas PATCH completion deducts `company_cost` exactly once through `car.deduct_balance()` from the holder selected by `balance_source` (car, company branch, or company). The car must not also be updated with `F("balance")` in the same request; the car save only persists `is_blocked_balance_update`, `last_meter`, and `fuel_consumption_rate`. The liter check uses `car.available_balance`.
- Other-service PATCH follows the same rule: after the `car.available_balance` check, `company_cost` is deducted once via `car.deduct_balance()` from the `balance_source` holder, with no `F("balance")` update on the car in the same request.
- Gas PATCH is authenticated (not worker-scoped): `start_time`, then `car_meter`+`motor_image`, then `amount`+`fuel_image`, with no time limit between start and amount. Assert car and station-branch balance deductions, khazna rows, oil-change GENERAL recipients, and MONEY recipients (station owners + actor; car-branch company managers + actor). Other-op PATCH is the assigned worker only; company MONEY goes to every `CompanyUser` for that company plus the worker.
- Also cover empty/invalid payloads, meter-vs-amount precedence, `amount` before `car_meter` (400 `car_meter_required`), completion more than 60s after start (allowed), zero fees, exact oil-change km, diesel vs wash/other types, exact car-balance completion, dashboard/station role retrieve-update, branch city/landing-page filters, operations petrol/diesel totals, and reports `date_to` / time windows.

## API conventions

- Tests target the versioned `/api/v1/` endpoints and use DRF's `APIClient`.
- Set `company_id` or `station_id` JWT claims through the shared `auth_client` fixture for scoped endpoints. `auth_client(user, ...)` returns a fresh authenticated client per call; `api_client` is always the unauthenticated one, so a class can build `self.client` in `setup` and still assert 401s with `api_client`.
- Shared test helpers: `set_balance` in `apps/companies/tests/helpers.py`, car URL builders in `apps/companies/tests/api/v1/car/helpers.py`, and station helpers (`worker_client`, `gas_url`, `gas_v2_url`, `other_url`, `other_v2_url`, `fund_balance_source`, cost helpers) in `apps/stations/tests/helpers.py`. Import them instead of redefining them per module.
- Auth API tests live in `apps/auth/tests/`, with one module per endpoint (`test_company_login.py`, `test_station_login.py`, `test_dashboard_login.py`, `test_profile.py`, `test_password_reset_request.py`, `test_password_reset_confirm.py`, `test_token_refresh.py`) plus `test_tasks.py` and `test_utils.py` for SendGrid. Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- Reuse `company_owner`, `company_branch_manager`, `station_owner`, `branch_manager`, `station_worker`, and dashboard user fixtures. Hash passwords with `set_login_password` before login assertions — most user fixtures store a raw password string.
- Company login is owner/branch-manager only and embeds `company_id` plus all company branch IDs. Station login is owner/manager/worker and embeds `station_id` (workers via `worker.station_branch.station_id`). Dashboard login is admin/finance/customer_support only. Wrong-role, inactive, and unknown-identifier attempts return 401 `invalid_credentials`.
- Profile GET adds role-specific `balance` (company total, managed-branch sum, station total, or 0 for workers) and `available_balance=0`. `phone_number` and `role` are read-only. Mock only SendGrid in `test_utils.py`; password-reset email uses the locmem backend and `django.core.mail.outbox`.
- Users API tests live in `apps/users/tests/api/v1/`, with one package per ViewSet (`user`, `customer_support`, `finance`, `company_owner`, `company_branch_manager`, `station_owner`, `station_branch_manager`, `worker`, `supervisor`, `firebase_token`) plus `test_dashboard_filters.py`. Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- Reuse `admin_user`, `finance_user`, `customer_support_user`, `supervisor`, `agent`, and the payload factories from `apps/users/tests/conftest.py`; company and station users come from the companies and stations conftests (the root `conftest.py` loads all three as plugins).
- `UserViewSet`, `CustomerSupportViewSet`, `FinanceViewSet`, and `SupervisorViewSet` are admin-only. `CompanyOwnerViewSet` is dashboard-only. Company branch managers allow company + dashboard (owners are company-scoped). Station staff endpoints, tested by role in `test_station_staff_permissions.py`: `workers` allow station owners (their station), branch managers (branches they manage) and dashboard, not workers, and `station_branch` can be changed by PATCH within that same scope (the reply sends it as an object, which the station app needs); `station-branch-managers` are read by owners and branch managers (their station) and written by owners and dashboard; `station-owners` are read by every station role (their station) and written by owners and dashboard, and an owner cannot set `role`, `station`, `is_staff` or `is_superuser`. Firebase tokens are authenticated; queryset is the current user only. Cover unauthenticated 401, wrong-role 403, queryset scoping, search/filters, password hashing, default `{phone}@petro.com` email, and branch-assignment side effects.
- Notifications API tests live in `apps/notifications/tests/` (`test_list.py`, `test_update.py`, `test_signals.py`, `test_tasks.py`, `test_fcm_manager.py`). The list is authenticated and current-user scoped. Dashboard roles get a real `unread_count`; company/station roles always receive `unread_count=0`. PATCH may only change `is_read`. FCM is autouse-mocked in root `conftest.py`; assert the mock from notification `post_save`. Test `FCMManager.send_fcm_message` against the original function captured in `apps/notifications/tests/conftest.py`.
- Geo API tests live in `apps/geo/tests/` (`test_cities.py`, `test_districts.py`). Cities and districts are unauthenticated GET-only (`http_method_names=["get"]`). Cover public list/retrieve, `country`/`city` filters, name search, `no_paginate`, newest-first ordering, nested district→city payload, and POST/PATCH/DELETE 405. There is no Country endpoint.

### Read-only dashboard roles (customer support and finance)

- `READ_ONLY_DASHBOARD_ROLES` in `apps/shared/permissions.py` holds `customer_support` and `finance`. Both are also in `DASHBOARD_ROLES`, so they pass `DashboardPermission`.
- `CustomerSupportReadOnlyPermission` (the name predates finance) allows `SAFE_METHODS` for everyone and blocks writes for both roles. Put it after `IsAuthenticated` next to the existing classes. Do not override `create` / `update` / `destroy` to block a role.
- Exception: the company and station khazna transaction viewsets use `KhaznaTransactionWritePermission`. Customer support only reads; finance may POST and PATCH but never PUT or DELETE. The base `khazna-transactions` viewset keeps finance read-only.
- Add the read-only class to every new view a dashboard role can write through, including the `super().get_permissions()` fallback of a per-action `get_permissions`. Endpoints for the user's own account (profile, notification `is_read`, firebase tokens) stay writable.
- `CustomerSupport` and `Finance` (`apps/users/models.py`) are proxies of `User` whose managers filter on the role and whose `save()` forces it. Admins manage them at `users/customer-support/` and `users/finance/` and in the Django admin.
- Tests: `test_customer_support_read_only.py` in `apps/companies/tests/api/v1/` and `apps/stations/tests/api/v1/`, plus the transaction and car-operation modules. `role_client(fixture_name)` in the root `conftest.py` builds a client with the claims that role logs in with.

### Feature tests (end-to-end business scenarios)

- Feature tests live in the root `tests/features/` package, one module per business scenario (`test_fueling.py`, `test_cash_request.py`, `test_company_onboarding.py`, `test_station_onboarding.py`, `test_company_money.py`, `test_station_money.py`, `test_other_services.py`, `test_dashboard_operations.py`, `test_reports.py`, `test_account_lifecycle.py`, `test_notifications.py`, `test_tenant_isolation.py`, `test_public_pages.py`, `test_ai_operations.py`). They differ from the per-app API tests: each runs a whole workflow across several `/api/v1/` endpoints in order and asserts the end state (balances, statuses, khazna rows, notifications).
- They carry the `feature` marker (registered in `pytest.ini`): `pytestmark = [pytest.mark.django_db, pytest.mark.feature]`. Run them alone with `venv/bin/python -m pytest -m feature`.
- Log in through the real login endpoints so the JWT claims come from the real flow. Use `sign_in(kind, user)` / `login(kind, user)` / `login_client(kind, token)` from `tests/features/helpers.py` (kind is `"company"`, `"station"`, or `"dashboard"`); it hashes the fixture's raw password first. Do not build clients with `auth_client` here.
- Create through the API whatever the scenario itself creates; use factories only for the starting point (geo data, services, the users/companies the scenario doesn't create). Shared multi-request steps (`fuel`, `start_fueling`, `complete_other_service`, balance/branch URL builders, `fresh_balance`) live in `tests/features/helpers.py`.
- `tests/features/conftest.py` mocks SMS, points `MEDIA_ROOT` at a temp dir, and adds `fees` (standard company/station fee percentages), `fuelable_car` (petrol car allowed every day), and `local_cache` (locmem cache + DB sessions, for admin-client and throttle tests). Add a new scenario as a new `test_*.py` module there.
- When a flow hits a known bug, assert the current behaviour with a short "Open issue"/"Known bug" note and `pytest.raises` where it 500s (e.g. the approve-PATCH `KeyError` on khazna transactions); do not route around it. `_success`/`_fail` name the happy vs failure branches as elsewhere.
- Each feature test body follows the **Given-When-Then** template with `# Given` / `# When` / `# Then` comment markers (a step with several requests may repeat When/Then). The shared Given usually lives in the class's `setup` fixture, so a test's `# Given` marks only its extra arrangement and may be omitted when there is none.
# AGENTS.md

Living guide for coding agents working on Petro Master backend.

## Product docs

`README.md` (setup, tooling, Celery) and `TODO.md` (open work) are the project docs. If `business-analysis.txt` or `documentation.txt` are added (neither exists at present), read them before planning and do not violate their rules unless the task asks for it. `apps/users/AGENTS.md` covers the users app; `apps/users/WORKFLOW.md` and `apps/stations/agent.md` are older notes, so trust the code where they differ.

## Docker

Layouts live in `docker/dev/` and `docker/prod/`. Each folder has a `Dockerfile`, `docker-compose.yml`, `entrypoint.sh`, `start.sh`, `up.sh`, and `down.sh`. Compose build context is the backend root. Do not run these stacks unless the task asks you to.

- **Dev**: Python 3.12 image with `requirements/dev.txt`, Django `runserver` on port 8000, Postgres 16, Redis 7, Celery worker, and Celery beat. The repo is bind-mounted. `ENVIRONMENT=local` and `DB_SSL_MODE=disable`. Optional overlay: project-root `.env` (`required: false`).
- **Prod**: Multi-stage image, non-root `app` user, Gunicorn, `collectstatic` on boot, healthcheck on `web` only. Same Postgres/Redis/Celery services without a source bind-mount. Override secrets via host env or `.env`.
- Entrypoint waits for Postgres and Redis, then runs `migrate` only when `RUN_MIGRATIONS=true` (web service). Celery processes reuse the same image with a different command.
- Convenience scripts: `docker/dev/up.sh` / `docker/prod/up.sh` (compose up --build) and matching `down.sh`. Pytest still runs with `venv/bin/python -m pytest`; Docker is not required for tests.

## Deployment and operations

- Server installs run under systemd: `make restart` / `make stop` manage `SERVICE_NAME` and, if installed, `<SERVICE_NAME>-celery` (unit template in `deploy/celery-worker.service`). Never run these unless asked.
- `make backup` runs `scripts/backup_db.sh` (`pg_dump` into `backups/`); `make backup-log`, `backup-log-tail`, `backup-cron-log` read its logs.
- Management commands: `process_ai_operations` (`make process_ai N`; reads pump images with OpenAI) and `process_ai_operations_v2`, `generate_company_snapshots`, `generate_station_snapshots`, `repair_khazna_transaction_links`, and data helpers `add_real_codes`, `codes`, `generate_fake_data`, `generate_dashbaord_data`, `generate_google_data`.

## Django admin

Cloning a car operation sets `CarOperation.cloned_from`. The clone keeps the source's `fuel_type`, or takes the car's when the source has none (station operations are saved without one). The direction chosen on the clone form is saved as `is_incoming` on both khazna rows of a completed clone (`is_internal=False`), not on the operation: True (وارد) charges the company and the station branch, False (صادر, completed sources only) gives the money back. The company reconciliations skip clones of completed operations, which their transactions already count; the station reconciliation does not.

The company home page (`car_operations[]`) and `car-operations/` (list and detail) send `is_cloned`, true when `cloned_from` is set; so do `stations/home/` (`last_operations[]`) and `stations/operations/`. Both apps show a badge for it.

Jazzmin admin. Beyond CRUD it has car QR-code printing, per-company "transactions vs operations", cloning a car operation (`apps/companies/operation_clone.py`, moves money and notifies), monthly inventory and operations reports, and AI response review. Money-creating transaction forms use `SingleSubmitAdminMixin` / `SingleSubmitFormMixin` (`apps/shared/mixins/single_submit.py`) so a form cannot be saved twice; use them for any new admin form that moves a balance. For a min/max filter on a decimal column, subclass `AmountRangeFilter` (`apps/companies/admin.py`) and set `title`, `parameter_name`, `field_name` and `range_parameters`; every such filter renders `admin/amount_range_filter.html`.

## Admin: parent → branch dependent dropdowns

Jazzmin list filters live in the search form. Selecting a filter does **not** reload the page; options become GET params only after Search.

`CompanyKhaznaTransactionAdmin` and `StationKhaznaTransactionAdmin` both use the same pattern:

- Branch list filter options load via AJAX when the parent (company/station) is selected. Do not require Search or a page refresh just to show options.
- The add/change form keeps the branch field empty until a parent is selected, then loads that parent’s branches.
- Approved/declined transactions are view-only (`has_change_permission` is False). Django then excludes every field from the ModelForm, so form `__init__` must not assume `company_branch` / `station_branch` exist.
- Branch fields are optional (`required=False`, model `null=True, blank=True`). Saving without a branch applies the transaction to the company/station.
- Endpoints:
  - `admin:accounting_companykhaznatransaction_branches_by_company`
  - `admin:accounting_stationkhaznatransaction_branches_by_station`
- Script is inlined from `apps/accounting/templates/admin/accounting/includes/dependent_branch.html` so it does not depend on collectstatic.
- Filter template: `apps/accounting/templates/admin/accounting/dependent_branch_filter.html`.

Do not populate a branch dropdown with every branch in the system. Always scope by the selected company or station.

## Testing Standards (Pytest)

When writing tests (especially using Pytest) for this project, you **must** adhere to the following senior backend standards:
- **URL Resolution**: Always use `django.urls.reverse` (e.g. `reverse("station-home")`) for endpoints. Never hardcode API URL strings.
- **Test classes**: Put tests in a `Test*` class per module. Keep `pytestmark` and helpers at module level. Method names end in `_success` or `_fail`.
- **Setup method**: Hold the code a class's tests share in a setup method on the class rather than repeating it per test. Use an autouse fixture named `setup` when it needs fixtures or the database — `setup_method` cannot request fixtures — and reserve plain `setup_method` for fixture-free setup (constants, payload templates). pytest builds a fresh instance per test, so `self` attributes never leak between tests.

```python
class TestCarUpdateBalance:
    @pytest.fixture(autouse=True)
    def setup(self, auth_client, company_owner, company, company_car):
        self.company = company
        self.car = company_car
        self.client = auth_client(company_owner, company_id=company.id)
        self.url = update_balance_url(company_car.id)

    def test_add_balance_success(self):
        set_balance(self.company, "100.00")

        response = self.client.post(
            self.url, {"amount": "40.00", "type": "add"}, format="json"
        )

        assert response.status_code == status.HTTP_200_OK
```

  Keep in setup only what most tests in the class need, never assert in it, and let each test still read as Arrange–Act–Assert.
- **Comprehensive Coverage**: Tests must cover all logical edge cases. Do not just test validation errors; ensure you test the full "happy path" (successful creation, balance deductions, profits). Test different permission layers for user roles (Owner vs Manager vs Worker).
- **Avoid Repetition**: Utilize `@pytest.mark.parametrize` where applicable to test multiple roles or conditions within the same test method.
- **Fixture Reusability**: Do not duplicate data creation in test methods. Create and utilize standard fixtures in `conftest.py` that fully model business requirements (e.g. `company`, `car`, `car_operation`).

## Background tasks (Celery)

- Calls to external services that should stay off the request path (push, SMS, email) are Celery tasks in their app's `tasks.py`: `apps/notifications/tasks.py` (`send_fcm_message_task`, `send_sms_task`) and `apps/auth/tasks.py` (`send_password_reset_email_task`). Keep tasks in installed apps so the worker autodiscovers them — `apps/shared` is not an installed app.
- Start a task with `run_task(task, *args, **kwargs)` from `apps/shared/task_runner.py`, never `.delay()` directly. `USE_CELERY` (env, default off) picks the mode: on → queued once the current transaction commits (nothing is sent for rolled-back work; a broker failure is logged, not raised); off → runs inline like a plain call (one attempt, no retries, exceptions reach the caller).
- Pass the JSON-serializable data the task needs (titles, phone numbers, tokens), not model instances. Retry only transient network errors (`autoretry_for`). Fire-and-forget tasks set `ignore_result=True`.
- Tests run inline (`USE_CELERY = False` in `config/settings_test.py`). Mock the adapter where the task module looks it up: `FCMManager.send_fcm_message` (root autouse), `apps.notifications.tasks.send_sms`, `apps.auth.tasks.send_mail`. To cover the Celery path, set `settings.USE_CELERY = True` and wrap the act in `django_capture_on_commit_callbacks(execute=True)`; `CELERY_TASK_ALWAYS_EAGER` then runs the queued task in-process. Exercise retries with `task.apply(...)`.

## Entity availability

`Company`, `CompanyBranch`, `Station`, and `StationBranch` each have an `is_available` boolean that defaults to `True`. Use this field to mark an entity unavailable without deleting it.

The stations API filters to available stations by default (`StationFilter`, so it also applies to retrieve and update). Supplying the `is_available` query parameter overrides that, including `is_available=false`. The station-branch API always returns available branches only.

This is separate from `Company.is_active`: `VerifyDriverView` refuses fueling for an inactive company.

## Companies App Overview

The `companies` app (`apps/companies`) manages company accounts, branches, cars, drivers, and their related operations and cash requests.

### Models (`apps/companies/models/`)
- **`Company`** (`company_models.py`): Represents a corporate client. Tracks balance, contact info, and status.
- **`CompanyBranch`** (`company_models.py`): A branch of a company. Tracks its own balance, managers, and various fees (service, cash request).
- **`Car`** (`company_models.py`): A vehicle belonging to a branch. Tracks fuel type, plate, tank capacity, balances, and operational limits. `balance_source` (`car` default, `branch`, `company`) picks which balance pays: read `car.available_balance` and charge with `car.deduct_balance()`, never `car.balance` directly.
- **`CarCode`** (`company_models.py`): QR code generation logic and unique identifier for a `Car`.
- **`Driver`** (`company_models.py`): A driver assigned to a branch, with license tracking.
- **`CarOperation`** (`operation_model.py`): Records a service or fueling event for a `Car`. Tracks cost, company/station deductions, profits, and images.
- **`CompanyCashRequest`** (`company_cash_models.py`): A request by a company driver for cash at a station. Includes OTP generation for verification.
- **`AIApiResponse`** (`ai_api_response_model.py`): Logs AI model processing results associated with a `CarOperation` (e.g., number extraction, match score).

### Views (`apps/companies/api/v1/views/`)
- **`CompanyViewSet`** (`company_views.py`): CRUD for companies with annotated counts (branches, cars, drivers, managers) and the `balance-check` reconciliation action (`apps/companies/balance_check.py`).
- **`CompanyBranchViewSet`** (`company_views.py`): Manages branches with endpoints for assigning managers (`/assign-managers`) and updating branch balances via internal transfers between branch and parent company (`/update-balance`).
- **`CompanyHomeView`** (`company_views.py`): Aggregates dashboard metrics for a company owner or branch manager, returning total cars, balances across entities, recent operations, and transactions.
- **`CarOperationViewSet`** (`car_operation_views.py`): Manages car service/fueling records. `export` builds the Excel file synchronously, notifies the user with the link, and returns `download_url`; `download-excel` serves it. Deletion is always rejected. Exports are saved under `media/excel_exports/<user_id>/` as `export_<timestamp>_<random>.xlsx`, and `download-excel` serves only the requesting user's own file whose name matches that pattern (`export_path` in `apps/companies/helper.py`); anything else is a 404. Never build a file path from a request parameter without the same check.
- **`CarViewSet` & `VerifyDriverView`** (`car_views.py`): 
  - **`CarViewSet`**: Manages car records. Features a custom `update-balance` action for transferring funds between a branch/company and a car, which also generates internal transactions and notifications. `update-balance` is refused while the car is blocked by an operation or when `balance_source` is not `car`. Prevents deleting cars with a positive balance. Car clients do not submit `created_by` or `updated_by`; `InjectUserMixin` owns these read-only audit fields.
  - **`VerifyDriverView`**: Station-facing endpoint that verifies a driver and car code before a service begins. It checks balances and daily fueling limits, calculates available liters, creates a `PENDING` `CarOperation`, and locks the car from receiving balance updates (`is_blocked_balance_update = True`).
- **`DriverViewSet`** (`car_views.py`): Driver CRUD, scoped for company owners and branch managers; any other authenticated role is unscoped (customer support and finance read-only). Deleting a driver with operations or cash requests returns 400 `protected`.
- **`CompanyCashRequestViewSet`** (`company_cash_request_views.py`): Manages driver cash requests at stations. Role-based scoping applies (Company vs Station users).
  - **`create`**: Initiates a request and deducts `company_cost` (amount + the driver branch's `cash_request_fees`) from the company balance when an owner creates it, otherwise from the driver's branch. One in-progress request per driver. The OTP is sent by SMS and notified to the creating owner.
  - **`partial_update`**: Used by Station Workers to approve an in-progress request (validating via OTP). Finalizes the workflow, deducts station costs (amount + station fees) from the station branch balance, logs transactions for both the company and the station, and sends out notifications.
  - **`destroy`**: Cancels an in-progress request, sets `REJECTED`, and refunds `company_cost` to the company (owner) or driver branch (anyone else), based on who cancels rather than who created it.

## `configrations` app

Endpoints: `configrations` (public site settings), `silders/` (public), `statistics/` (admin-only), `contact-us/` (public; validates and returns 200 without storing or sending anything), `company-snapshots/`, `station-snapshots/`.

### Company snapshots

- `CompanySnapshot` (`configrations/models.py`) stores one company's branch/car counts, company/branches/cars balances, net transactions (approved, non-internal rows with a direction; the NULL-direction rows written for cash requests are skipped), completed operations' `company_cost` (clones of completed operations are left out; their transaction is counted instead), not-rejected cash requests' `company_cost` (`cash_requests_cost`, taken off a balance when the request is raised), and `difference` = (net transactions − operations cost − cash requests cost − total held balance) − the sum of the company's previous snapshots' `difference`. So each snapshot holds only what moved since the earlier ones (a live 500 after a 500 snapshot stores 0), and a company's snapshots add up to its live difference. Migration `0010` rewrote the older rows that way; `0011` added `cash_requests_cost` (0 on older rows). The company admin's transactions-vs-operations report uses the same `collect_transactions_vs_operations`, so it shows the cash requests row too. The figures are computed while the company row is locked (`select_for_update`), so two snapshots taken at once can't both count the same movement. The figures come from `collect_transactions_vs_operations` in `apps/companies/balance_check.py` via `company_snapshot_figures` (`configrations/company_snapshots.py`); `take_company_snapshot` stores them for one company.
- The Django admin (`CompanySnapshotAdmin` in `configrations/admin.py`) has no change or delete. Its "Add" form asks only for the company (autocomplete); `save_model` fills every figure from `company_snapshot_figures`, so it stores the same row the command would. The list has search by company name, a `created` date drill-down, and a `difference` min/max filter, both bounds inclusive. The dashboard lists it read-only at `GET /api/v1/configrations/company-snapshots/` (`DashboardPermission`; filters `company`, `date_from`, `date_to`; `search` on company name; newest first).
- `python manage.py generate_company_snapshots` writes one snapshot per company, `--batch-size` companies at a time (default 3) with `--pause` seconds between batches (default 2). Each run adds new rows; history is kept. Tests patch the command's `time.sleep` instead of waiting.

### Station snapshots

- `StationSnapshot` mirrors `CompanySnapshot` for a station: branch count, station/branches balances, net transactions, completed operations' `station_cost`, approved cash requests' `station_cost` (`cash_requests_cost`), and `difference` = (net transactions − operations cost − cash requests cost − total held balance) − the sum of the station's previous snapshots' `difference`. Figures come from `collect_station_reconciliation` (`apps/stations/balance_check.py`) via `station_snapshot_figures` / `take_station_snapshot` (`configrations/station_snapshots.py`).
- Net transactions count only approved, non-internal station khazna rows that have a direction (`is_incoming` set; outgoing adds to the balance, incoming takes off it). The rows `generate_station_transaction` writes for operations and cash requests have no direction and are skipped, because their cost is counted from `CarOperation` / `CompanyCashRequest`. An old manual row with no direction therefore shows up in the station's first snapshot difference.
- Admin `StationSnapshotAdmin` (add by station only, no change/delete, `difference` min/max filter, search by station name), API `GET /api/v1/configrations/station-snapshots/` (`DashboardPermission`; filters `station`, `date_from`, `date_to`; `search` on station name), and `python manage.py generate_station_snapshots` (same `--batch-size` / `--pause` as the company command).

## Concurrency: money paths

Any code that reads a balance or a status and then acts on it locks first, inside `transaction.atomic()`, always in this order so two requests never deadlock: the record being processed (operation, cash request, khazna transaction: `apps.shared.locks.locked_status` or `select_for_update()`), then company -> company branch -> car (`apps.companies.locks.lock_car_for_spending`, `lock_rows`), then station -> station branch. Balances change with `F()` updates (`Car.deduct_balance`, `_move_balance`, station-branch charges), never `x.balance = x.balance - n; x.save()`. Checks (enough balance, still pending/in progress, one open cash request per driver, odometer) are repeated on the locked rows. `generate_*_transaction(balance_holder=...)` must run after the balance UPDATE in the same transaction, so `balance_after` is exact. `ATOMIC_REQUESTS` is off: a view that moves money needs its own `@transaction.atomic`.

## Accounting App Overview

The `accounting` app (`apps/accounting`) tracks khazna (cash-box) transactions for companies and stations.

### Models (`apps/accounting/models.py`)
- **`KhaznaTransaction`**: Concrete base model (multi-table inheritance). `is_incoming=True` **decreases** the linked balance; otherwise it increases it. `update_company_balance`/`update_station_balance` go through `_move_balance`, an atomic `F()` update of the balance column only. `balance_after` stores the moved account's balance right after the transaction: `_move_balance` records it, and every `generate_company_transaction` / `generate_station_transaction` call passes `balance_holder=` (the car's `balance_holder` for operations, the station branch for station costs, the car or branch a transfer is for, the company or branch a cash request was charged to) so the helper reads that row's balance; call it after the balance moved. It stays NULL for pending/declined rows and rows written before migration `accounting 0006`. The company-role transaction list returns `created_by` as `{id, name}` only (no phone).
- **`CompanyKhaznaTransaction`**: Adds `company` (required FK) and `company_branch` (nullable FK) plus `for_what`.
- **`StationKhaznaTransaction`**: Adds `station` (required FK) and `station_branch` (nullable FK).
- Code that records money movements uses `generate_company_transaction` / `generate_station_transaction` (`apps/accounting/helpers.py`). These only write the row; the caller moves the balance.
- `repair_khazna_transaction_links` fixes child rows orphaned from their base row (partial database restores).

### Views (`apps/accounting/api/v1/views.py`)
- **`KhaznaTransactionViewSet`**: `IsAuthenticated` only (plus `CustomerSupportReadOnlyPermission`, so finance is read-only here), full CRUD, no `InjectUserMixin` — clients must supply `created_by` themselves. `get_queryset` only special-cases `CompanyOwner`/`CompanyBranchManager` by filtering `.filter(company=...)`, but the base model has no `company` field, so those two roles get an unhandled `FieldError` (500), not a scoped list. Every other authenticated role (dashboard, station roles) gets the fully unscoped queryset.
- **`CompanyKhaznaTransactionViewSet`**: `EitherPermission([CompanyPermission, DashboardPermission])` plus `KhaznaTransactionWritePermission` for every action (create/update/destroy included). Owners are scoped to their company; branch managers to `company_branch__managers__user_id` (their specific branch only). `CreateCompanyKhaznaTransactionSerializer` redeclares `company_branch` as `required=True`, so branch-less company-level charges cannot be created through the API, and the branch must belong to the sent company. On `status=APPROVED`, it deducts/credits the branch (or company, if no branch) balance and notifies branch managers (or company owners).
- **`StationKhaznaTransactionViewSet`**: `EitherPermission([StationPermission, DashboardPermission])`. Station owners scoped to their station; **station branch managers are scoped to the whole station** (`station__branches__managers__user`), not just their managed branch — unlike the company side; workers are scoped to `created_by=self.request.user`.
- **Known bug (both `Update*Serializer`s)**: `validate()` does `attrs["company_branch"]` / `attrs["station_branch"]` with direct indexing, not `.get()`. Since that field is not required on partial update, a typical approve/decline PATCH like `{"status": "approved"}` that omits the branch raises an unhandled `KeyError` (500) instead of a clean validation error.
- `CreateStationKhaznaTransactionSerializer.validate()` also indexes `attrs["station_branch"]`, so a create without a branch raises the same `KeyError`. Update serializers also compare `company` / `station` with the branch's, so a PATCH needs both.
- Approved or declined transactions cannot be updated through the API.
- Deleting a transaction never reverses the balance change it caused — mutation only happens in `create`/`partial_update`.

### Testing (`apps/accounting/tests/`)
- API tests live in `apps/accounting/tests/api/v1/` (model, admin, and repair-command tests sit beside them in `tests/`), one package per viewset (`khazna_transaction`, `company_transaction`, `station_transaction`), each with `helpers.py` plus `test_list.py` / `test_retrieve.py` / `test_create.py` / `test_update.py` / `test_destroy.py`. Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- `apps/accounting/tests/conftest.py` adds `khazna_transaction_factory` and `station_transaction_factory` (no model factory existed for the station side); reuse `company_transaction_factory` from `apps/companies/tests/conftest.py`.
- The known `KeyError`/`FieldError` bugs above are asserted with `pytest.raises`, per the "assert actual behavior" standard — do not silently "fix" the test by avoiding the buggy payload shape.

## Auth App Overview

The `auth` app (`apps/auth`) issues JWT sessions for company, station, and dashboard users and handles profile + password-reset flows.

### Views (`apps/auth/v1/views.py`)
- **`CompanyLoginAPIView`**: Unauthenticated. Accepts email or phone `identifier`. All three login views use `LoginRateThrottle`. Allows `company_owner` and `company_branch_manager` only. Tokens carry `company_id`; the body also returns `user` and all company `branches`.
- **`StationLoginAPIView`**: Unauthenticated. Allows station owner, branch manager, and worker. Tokens carry `station_id` from `stationowner.station` or `worker.station_branch.station_id`.
- **`DashboardLoginAPIView`**: Unauthenticated. Allows `DASHBOARD_ROLES` (admin, finance, customer_support). Tokens do not embed company/station claims.
- **`CustomTokenRefreshView`**: Copies `company_id` / `station_id` from the refresh token onto the new access token. Company/station roles without those claims are rejected.
- **`ProfileAPIView`**: Authenticated retrieve/update of the current user. Password is write-only; phone and role are read-only. `to_representation` adds role-specific `balance` and `available_balance`.
- **`PasswordResetRequestAPIView`** / **`PasswordResetConfirmAPIView`**: Unauthenticated. Request returns 404 `user_not_found` for an unknown email, otherwise emails a 24-hour token via `send_password_reset_email_task` (Django `send_mail`), through `run_task`. Confirm GET renders HTML; POST sets the password and clears the token.

### Testing
- Auth API tests live in `apps/auth/tests/` with one module per endpoint. Reuse shared user/company/station fixtures and `apps/auth/tests/helpers.py` (`set_login_password`, URL reverses, JWT helpers).
- Cover successful logins by email and phone, JWT claims, wrong-role/inactive/unknown credentials, profile balances per role, reset email/outbox, expired tokens, and refresh-token claim copying. Mock SendGrid only in `test_utils.py`; reset emails use the locmem backend.

## Notifications App Overview

The `notifications` app (`apps/notifications`) stores in-app notifications and fans them out over FCM.

- **`NotificationViewSet`**: Authenticated list + PATCH. Queryset is `user=request.user`. Search `title`/`description`; filter `is_read` and `type` (iexact). List adds `unread_count` for dashboard roles only (always `0` for company/station). PATCH serializer accepts `is_read` only. No retrieve/create/delete.
- Creating a `Notification` fires `post_save` → `run_task(send_fcm_message_task, ...)` → `FCMManager.send_fcm_message` with that user's Firebase tokens. Updates do not resend. `user=None` raises on send because the signal dereferences `instance.user.firebase_tokens`.
- Tests live in `apps/notifications/tests/`. Mock FCM at `FCMManager.send_fcm_message`; unit-test the real sender via `ORIGINAL_SEND_FCM`.

## Geo App Overview

The `geo` app (`apps/geo`) is the country → city → district catalog.

- **`CityViewSet`** / **`DistrictViewSet`**: Unauthenticated GET-only. Filter cities by `country`, districts by `city`; search by `name`; order by `-id`. District list/retrieve nest the full city (`id`, `name`, `country` PK). There is no Country API.
- Tests live in `apps/geo/tests/`. Reuse root `geo_data` plus `other_country` / `other_city` / `other_district` from that package's conftest.

## Stations App Overview

The `stations` app (`apps/stations`) manages gas station networks, their physical branches, available services, and financial operations initiated by workers.

### Models (`apps/stations/models/`)
- **`Service`** (`service_models.py`): Represents a service (petrol, diesel, wash, other) offered across the system, including cost and unit data.
- **`Station`** (`stations_models.py`): A high-level entity representing a gas station network. Holds an overall balance.
- **`StationBranch`** (`stations_models.py`): A physical branch of a station. Maintains its own balance and tracks specific fee percentages (e.g. `cash_request_fees`).
- **`StationService` & `StationBranchService`** (`stations_models.py`): Mapping models to assign global services to specific stations and branches.

### Views (`apps/stations/api/v1/views/`)
- **`ServiceViewSet`** (`service_views.py`): Any authenticated role reads; only admin writes (the catalogue is shared by every station). Station owners and branch managers see only services not yet assigned to their branches.
- **`StationViewSet`** (`station_views.py`): CRUD for Stations with aggregated metrics (branch counts, combined balances).
- **`StationHomeAPIView`** (`station_views.py`): Returns home metrics for station roles (workers get zero balances), summarizing balances (base vs distributed), worker counts, and recent operations. For a branch manager both balances are the managed branches' money, so `total_balance` counts it once.
- **`StationOperationsAPIView` & `StationReportsAPIView`** (`station_views.py`): Provides scoped lists of operations and advanced reporting (e.g., aggregated balances by service type, date/time filtering) based on user role.
- **`StationBranchViewSet`** (`station_branch_views.py`): Manages branches with custom actions to assign managers (`/assign-managers`), assign services (`/assign-services`, `/add-service`, `/delete-service`, plus `GET /services` and `/available-services`), and perform internal balance transfers between a Station and a Branch (`/update-balance`).
- **`StationGasOperationAPIView` & `StationOtherOperationAPIView`** (`car_operations_views.py`): Core endpoints used by Station Workers to process and finalize operations.
  - **`StationGasOperationAPIView`**: Handles fuel operations. Validates amounts against car limits, calculates company vs station costs, charges the car's `balance_source` holder and the station branch, records internal transactions, and triggers system notifications.
  - **`StationGasOperationV2APIView`** (`apps/stations/api/v2/views.py`, `/api/v2/stations/gas-operations/{id}/`): the same flow as v1, which also has no time limit now (`max_fueling_time = None` in both); `start_time` is still required. Tests: `apps/stations/tests/api/v2/gas_operation/`.
  - **`StationOtherOperationAPIView`**: Similar flow but tailored for non-fuel services (like washing), utilizing branch-specific `other_service_fees`.
  - **`StationOtherOperationV2APIView`** (`apps/stations/api/v2/views.py`, `/api/v2/stations/other-operations/{id}/`): the v1 other-service flow unchanged, served under v2 so clients can use one prefix for both operation types. Tests: `apps/stations/tests/api/v2/other_operation/`.

### Testing (`apps/stations/tests/`)
- Tests live in `apps/stations/tests/api/v1/` with one package per area: `station`, `station_branch`, `service`, `home`, `operations`, `reports`, `gas_operation`, `other_operation`. Wrap tests in a `Test*` class; method names end in `_success` or `_fail`.
- Reuse `station`, `branch`, `station_owner`, `branch_manager`, `station_worker`, `service`, `other_service`, `gas_operation`, `other_operation`, plus factories in `apps/stations/tests/conftest.py` (`station_factory`, `station_branch_factory`, `station_branch_service_factory`).
- Shared helpers (`gas_url`, `other_url`, `image_file`, `gas_costs`, `other_costs`, `notification_user_ids`) live in `apps/stations/tests/helpers.py`. Multipart image uploads are required for meter/amount/other-op patches.
- `StationGasOperationAPIView` PATCH is authenticated only (not worker-scoped; read-only roles blocked). `car_meter` may not be lower than `car.last_meter` for odometer cars. Completing `amount` requires `start_time` (no time limit: `max_fueling_time = None`), `fuel_image`, a saved `car_meter` for every car, odometer or not (else 400 `car_meter_required`), and amount ≤ min(permitted or tank, floor(`car.available_balance` / company_liter_cost)). `company_liter_cost` = service cost + `fees`% of the company branch; `station_cost` = amount × (service cost + station branch `fees`, added as a flat figure); `profits` = company_cost − station_cost. `company_cost` is charged through `car.deduct_balance()` and `station_cost` is taken from `station_branch.balance` (the station balance is unchanged).
- Gas MONEY notifications: all `StationOwner` rows for the JWT `station_id` plus the acting user; company MONEY goes to managers of that car's company branch plus the acting user (not the company owner). Company MONEY messages (gas, other services, dashboard create/update, clones) end with `car.balance_source_name`, the balance that paid; station messages do not name it. Oil-change GENERAL goes to company owners and that branch's managers. The gas company khazna row is `is_internal=True`; the station row and both other-operation rows are not.
- `StationOtherOperationAPIView` is worker-scoped and requires `service__isnull=True`. Completing charges `company_cost` (cost + company branch `other_service_fees`%) to the car's `balance_source` holder only; the station branch balance is not changed, though a station khazna row records cost − station `other_service_fees`%. Station MONEY: all station owners plus the worker. Company MONEY: all `CompanyUser` rows for the company plus the worker.
- DELETE on either operation endpoint removes a pending/in-progress operation and unblocks the car. The gas DELETE is not worker-scoped.
- `StationViewSet` list/create are dashboard-only; retrieve/PATCH allow dashboard or station roles; DELETE only requires authentication, so company roles can reach it. Delete returns 400 `has_operations` when any `CarOperation` (any status) ran at one of the station's branches. `StationBranchViewSet` list is public; create is dashboard-only; `update-balance` is station-owner-only; other writes need a station owner, station branch manager or admin (`StationAdminOrDashboardPermission`); reads only require authentication. The queryset is scoped for station owners and branch managers. A branch-to-station withdrawal records its khazna row without `station_branch`. `StationHomeAPIView` / `StationReportsAPIView` require station roles; operations list is authenticated and role-scoped.
- Model smoke tests remain in `apps/stations/tests/test_models.py`.
