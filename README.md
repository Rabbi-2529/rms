# RMS: Restaurant Management System

Multi-tenant restaurant SaaS: **Root → Restaurant → Branch → Staff**, with subscription plans that limit branches and users.
Phase plan: [PROJECT_PHASES.md](PROJECT_PHASES.md)

```
rms/
├── PROJECT_PHASES.md
└── backend/                 # Django + DRF API (Phase 1 done)
    ├── config/              # settings, urls
    └── apps/
        ├── core/            # audit log, permissions, tenant scoping, plan-limit error
        ├── users/           # custom User, roles, JWT + PIN login
        ├── tenants/         # Restaurant, Branch (plan limits)
        └── subscriptions/   # Plan, Subscription, Invoice, billing rules
```

Folders for the Flutter apps (`apps_flutter/`) and the React web admin (`web/`) will be added in later phases.

## Run the backend (Windows PowerShell)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python manage.py migrate
.venv\Scripts\python manage.py seed_plans
.venv\Scripts\python manage.py createsuperuser   # this account is the platform ROOT
.venv\Scripts\python manage.py runserver
```

- Swagger API docs: http://127.0.0.1:8000/api/docs/
- Django admin: http://127.0.0.1:8000/admin/
- Tests: `.venv\Scripts\python manage.py test apps`
- Daily job (cron / Task Scheduler / Celery beat later): `python manage.py check_subscriptions`

SQLite is used by default. Set `POSTGRES_DB` (and friends) in `.env` to use PostgreSQL.

## How access works

| Who | Can do |
|---|---|
| **Root** (`createsuperuser`) | Creates restaurants with owner, plan and main branch; suspends or activates them; changes plan; gives or blocks branch creation; adds extra branch or user slots; issues invoices and marks them paid |
| **Owner** | Creates branches (within the limit) and staff; edits the restaurant profile; sees invoices and audit log |
| **Manager** | Sees only their branch; creates cashiers, waiters, chefs and storekeepers in it |
| **Staff** | Only the modules their role allows, and only if the plan includes them |

**Branch rule:** the owner may add a branch only when
`restaurant active` AND `subscription active/trial/grace` AND `can_create_branch` AND
`active branches < plan.max_branches + extra_branch_limit` (Enterprise = unlimited).

If a limit is hit, the API returns **403** with a code that the apps use to show an "Upgrade plan" button:

```json
{"detail": "Your Starter plan allows 1 branch(es). Upgrade your plan to add more.",
 "code": "branch_limit_reached", "limit": 1, "used": 1}
```

Seeded plans (prices are placeholders, edit them in admin or `/api/root/plans/`):

| Plan | Branches | Users | Modules |
|---|---|---|---|
| Starter | 1 | 5 | oms, inventory |
| Basic | 3 | 20 | oms, inventory, accounts, crm, reports |
| Pro | 10 | 100 | all |
| Enterprise | unlimited | unlimited | all |

The subscription moves through these states: active → **grace** (7 days after the end date, still fully usable) → **expired** (read-only until paid).
Trials expire with no grace period. Suspended restaurants cannot log in.

## API map

| Area | Endpoints |
|---|---|
| Auth | `POST /api/auth/login/`, `pin-login/`, `refresh/`, `logout/`, `GET/PATCH me/`, `POST me/pin/`, `change-password/`, `password-reset/`, `password-reset/confirm/` |
| Root | `/api/root/restaurants/` (+ `suspend/`, `activate/`, `branch-access/`, `change-plan/`, `renew/`), `/api/root/plans/`, `/api/root/invoices/` (+ `mark-paid/`, `void/`), `/api/root/stats/`, `/api/root/audit-logs/` |
| Restaurant | `GET/PATCH /api/restaurant/` (profile, plan, usage), `/api/branches/` (+ `activate/`, `deactivate/`), `/api/users/` (+ `activate/`, `deactivate/`, `reset-password/`, `set-pin/`), `/api/roles/`, `/api/plans/`, `/api/invoices/`, `/api/audit-logs/` |

Branches and users are never deleted, only deactivated, so their history stays.

### Example: Root creates a restaurant

```http
POST /api/root/restaurants/
Authorization: Bearer <root access token>

{
  "name": "Spice Garden",
  "plan": 1,
  "billing_cycle": "monthly",
  "start_trial": false,
  "owner": {"username": "spice_owner", "password": "<strong password>", "email": "owner@example.com"}
}
```

### For later modules (POS, inventory, ...)

```python
from apps.core.audit import AuditMixin
from apps.core.mixins import TenantScopedMixin, get_active_branch

class OrderViewSet(TenantScopedMixin, AuditMixin, viewsets.ModelViewSet):
    required_module = "oms"          # plan must include it AND role must allow it
    action_roles = {"destroy": {Role.OWNER, Role.MANAGER}}
    ...
    def get_create_kwargs(self):
        return {"restaurant": self.request.user.restaurant, "branch": get_active_branch(self.request)}
```

Owners pick the branch they're working on with the `X-Branch-ID` header; branch staff always use their own branch.
