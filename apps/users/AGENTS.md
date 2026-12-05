# Users App — Agent Guide

## Purpose

Identity and access management for the entire Petro Master platform. All user types, roles, permissions, and authentication flows are defined here.

## Architecture

### Model Hierarchy

```
User (AbstractUser + TimeStampedModel)
├── CompanyUser          → FK to Company
├── StationOwner         → FK to Station
├── Worker               → FK to StationBranch
├── Supervisor           → M2M to District, credit_limit
└── Agent                → M2M to District, FK to Supervisor, credit_limit

Proxy models (no table; save() forces the role):
├── CustomerSupport
└── Finance

Junction / Support Models:
├── CompanyBranchManager  → CompanyUser ↔ CompanyBranch
├── StationBranchManager  → StationOwner ↔ StationBranch
└── FirebaseToken         → User ↔ FCM token
```

### Key Design Decisions

- **Multi-table inheritance**: Each user type is a separate model inheriting from `User`. This allows type-specific fields (e.g., `station` on `StationOwner`) while sharing the base auth system.
- **Role field on User**: A `CharField` with `TextChoices` that determines permissions. Set automatically in `save()` for `Worker`, `Supervisor`, `Agent`, `CustomerSupport`, and `Finance`.
- **JWT claims for scoping**: `company_id` and `station_id` are embedded in JWT tokens and extracted by `CompanyMiddleware` to scope queries without extra DB hits.
- **Phone number as username**: `USERNAME_FIELD = "phone_number"`. The create serializers default a missing email to `{phone_number}@petro.com` (the manager does not).

## File Map

| File | Purpose |
|---|---|
| `models.py` | User hierarchy, FirebaseToken, junction models |
| `middleware.py` | `CompanyMiddleware` — extracts company_id/station_id from JWT |
| `admin.py` | Custom admin per user type (delete disabled on some, including `User`, `CustomerSupport`, `Finance`) |
| `v1/urls.py` | DRF router registrations |
| `v1/managements.py` | `CustomUserManager` — phone_number-based user creation |
| `v1/filters.py` | `UserFilter`, `CompanyOwnerFilter`, `CompanyBranchManagerFilter`, `StationOwnerFilter`, `StationBranchManagerFilter`, `WorkerFilter` |
| `v1/views/users_view.py` | `UserViewSet` (dashboard users), `FirebaseTokenViewSet` |
| `v1/views/company_users_view.py` | `CompanyOwnerViewSet`, `CompanyBranchManagerViewSet` |
| `v1/views/station_users_view.py` | `StationOwnerViewSet`, `StationBranchManagerViewSet`, `WorkerViewSet` |
| `v1/views/agent_views.py` | `SupervisorViewSet` |
| `v1/views/customer_support_views.py` | `CustomerSupportViewSet` |
| `v1/views/finance_views.py` | `FinanceViewSet` |
| `v1/serializers/user_serializers.py` | Dashboard user, customer support, finance, and Firebase token serializers |
| `v1/serializers/company_user_serializer.py` | Company owner/manager serializers |
| `v1/serializers/station_serializer.py` | Station owner/manager/worker serializers |
| `v1/serializers/agent_serializer.py` | Supervisor serializers |
| `tests/conftest.py` | User fixtures and payload factories |
| `tests/api/v1/` | API tests, one package per ViewSet |

## API Endpoints

All under `/api/v1/users/`:

| Endpoint | ViewSet | Permission |
|---|---|---|
| `/users/` | `UserViewSet` | Admin |
| `/customer-support/` | `CustomerSupportViewSet` | Admin |
| `/finance/` | `FinanceViewSet` | Admin |
| `/company-owners/` | `CompanyOwnerViewSet` | Dashboard |
| `/company-branch-managers/` | `CompanyBranchManagerViewSet` | Read: Company (own company) or Dashboard. Write: Company owner or Dashboard |
| `/station-owners/` | `StationOwnerViewSet` | Read: Station (own station) or Dashboard. Write: Dashboard only |
| `/station-branch-managers/` | `StationBranchManagerViewSet` | Read: Station owner or branch manager (own station) or Dashboard. Write: Station owner or Dashboard |
| `/workers/` | `WorkerViewSet` | Station owner (own station), branch manager (managed branches) or Dashboard; no PUT |
| `/supervisors/` | `SupervisorViewSet` | Admin |
| `/firebase-tokens/` | `FirebaseTokenViewSet` (POST, DELETE, `delete-by-token`) | Authenticated |

Customer support and finance are read-only on these endpoints (except their own Firebase tokens). Dashboard statistics are served by `configrations/statistics/`, not this app.

## Permission System

Permissions are defined in `apps/shared/permissions.py` and use role-based checks:

```python
AdminPermission        → role == "admin"
DashboardPermission    → role in ["admin", "finance", "customer_support"]
CompanyPermission      → role in ["company_owner", "company_branch_manager"]
StationPermission      → role in ["station_owner", "station_branch_manager", "station_worker"]
CompanyOrDashboardPermission → company or dashboard roles
EitherPermission([A, B]) → A or B
CustomerSupportReadOnlyPermission → blocks writes by customer_support and finance
KhaznaTransactionWritePermission  → finance may POST/PATCH transactions
```

## Data Scoping

| User Role | Scoping Mechanism |
|---|---|
| Company Owner | `request.company_id` from JWT |
| Company Branch Manager | Assigned branches (`managers__user`) for branches, cars, drivers; `request.company_id` where an endpoint is company-wide (cash requests) |
| Station Owner | `request.station_id` from JWT |
| Station Branch Manager | `station_branch__managers__user` reverse relation |
| Dashboard roles | No scoping (see all; customer support and finance mostly read-only) |

## Common Patterns

### Creating a new user type
1. Add role to `User.UserRoles`
2. Create model inheriting from `User` (or `AbstractBaseModel` for junctions)
3. Override `save()` to auto-set role if needed
4. Create serializer with `make_password()` for password hashing
5. Create ViewSet with appropriate permissions
6. Register in `v1/urls.py`
7. Add admin class in `admin.py`

### Password handling
- Always use `make_password()` before saving
- Always validate `confirm_password` matches
- Never return password in API responses (`write_only=True` or `to_representation` pop)

### Email defaults
When email is not provided, it defaults to `{phone_number}@petro.com`.

### Audit fields
Use `InjectUserMixin` to auto-set `created_by` and `updated_by`:
```python
class MyViewSet(InjectUserMixin, viewsets.ModelViewSet):
    ...
```

## Testing

```bash
# Run all users API tests
venv/bin/python -m pytest apps/users/tests/ -v

# Run a ViewSet package
venv/bin/python -m pytest apps/users/tests/api/v1/worker/ -v
```

### Layout
Tests live in `apps/users/tests/api/v1/` with one package per ViewSet (`user`, `customer_support`, `finance`, `company_owner`, `company_branch_manager`, `station_owner`, `station_branch_manager`, `worker`, `supervisor`, `firebase_token`). Wrap tests in a `Test*` class; method names end in `_success` or `_fail`. URL helpers are in `apps/users/tests/helpers.py`; model and manager tests sit directly in `tests/`.

### Test fixtures
- Root `conftest.py`: `api_client`, `auth_client`, `role_client`, `geo_data`, `mock_firebase_notifications`
- `apps/users/tests/conftest.py`: `admin_user`, `finance_user`, `customer_support_user`, `driver_user`, `supervisor`, `agent`, extra company/station users, payload factories, `firebase_token_factory`

### Auth in tests
```python
client = auth_client(user)                    # Basic auth
client = auth_client(user, station.id)        # With station_id claim
client = auth_client(user, company_id=co.id)  # With company_id claim
```

### What to cover
- Unauthenticated 401 and wrong-role 403 for every ViewSet
- Admin-only dashboard users, customer support, finance, and supervisors; dashboard-only company owners; company branch managers (company roles read their own company; only owners and the dashboard write); station owner/branch manager + dashboard for station managers and workers (workers themselves get 403)
- Password hashing, default `{phone}@petro.com` email, search/filters, and worker/manager branch scoping
- Firebase tokens are current-user scoped; `delete-by-token` must not remove another user's token
- `CompanyBranchManagerViewSet` creates with `CompanyBranchManagerSerializer`: the role is always `company_branch_manager`, never sent by the client, and assigned branches must belong to the manager's company

## Dependencies

- `apps/shared/constants.py` — Role groups (DASHBOARD_ROLES, COMPANY_ROLES, STATION_ROLES)
- `apps/shared/permissions.py` — Permission classes
- `apps/shared/mixins/inject_user_mixins.py` — InjectUserMixin
- `apps/shared/base_exception_class.py` — CustomValidationError
- `apps/companies/models/` — Company, CompanyBranch
- `apps/stations/models/` — Station, StationBranch
- `apps/geo/models/` — District
