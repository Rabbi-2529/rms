# RMS — Restaurant Management System
## Project Phase Plan

**Stack:** Python · Django · Django REST Framework · PostgreSQL · Redis · Celery · Django Channels · Flutter (Mobile + Desktop) · React (Web Admin)
**Total duration:** ~32 weeks (≈ 8 months) · **MVP:** end of Week 12

---

## Access Hierarchy

```
ROOT (Super Admin / Platform Owner)
 └── Restaurant (Tenant)  ← Root creates + assigns Plan
      └── Branch          ← Owner creates, limited by Plan
           └── Staff      ← Manager, Cashier, Waiter, Chef, Storekeeper, Accountant, HR
```

| Role | Can do |
|---|---|
| **Root** | Create/suspend restaurants, manage plans, set `can_create_branch`, add extra branch limit, see all usage & billing |
| **Restaurant Owner** | Create branches (within plan limit), create users, see all branches + consolidated reports |
| **Branch Manager** | Manage own branch: menu, staff, stock, reports |
| **Staff** | Only their own module screens (POS, kitchen, store, accounts, HR) |

## Subscription Plans

| Plan | Branches | Users | Modules |
|---|---|---|---|
| Starter | 1 | 5 | OMS/POS, Basic Inventory |
| Basic | 3 | 20 | + Accounts, CRM |
| Pro | 10 | 100 | + HRM, Payroll, Stock Transfer, Advanced Reports |
| Enterprise | Unlimited / Custom | Unlimited | All + API access + White-label |

**Branch creation rule:** `restaurant.is_active AND restaurant.can_create_branch AND branches.count() < plan.max_branches + extra_branch_limit`

---

## Phase Overview (Timeline)

| # | Phase | Weeks | Duration |
|---|---|---|---|
| 0 | Discovery & Design | 1–2 | 2 wks |
| 1 | Core Platform (Tenant, Plans, Branch, Auth, RBAC) | 3–6 | 4 wks |
| 2 | OMS / POS | 7–12 | 6 wks |
| — | **🚀 MVP Release (Pilot restaurant)** | **12** | — |
| 3 | Inventory | 13–17 | 5 wks |
| 4 | Accounts | 18–22 | 5 wks |
| 5 | HRM & Payroll | 23–26 | 4 wks |
| 6 | CRM & Loyalty | 27–29 | 3 wks |
| 7 | Mobile & Desktop Apps (Flutter) | 5–29 | Parallel |
| 8 | Reports & Dashboards | 28–30 | 2 wks (overlap) |
| 9 | QA, Security & Launch | 30–32 | 3 wks |

---

## Phase 0 — Discovery & Design (Week 1–2)

**Goal:** Lock requirements so development doesn't change direction later.

- Interview 2–3 restaurant owners (single + multi-branch)
- Final module feature list & plan matrix
- ER diagram / database schema (all tables carry `restaurant_id`, `branch_id`)
- API contract (OpenAPI / Swagger draft)
- UI/UX wireframes: Web Admin, POS Desktop, Waiter App, Owner App, Kitchen Display
- Project setup: Git repo, branching rules, CI pipeline, Docker, dev/staging servers

**Deliverables:** SRS document, ER diagram, Figma wireframes, repo + CI ready
**Exit criteria:** Client signs off on scope and wireframes

---

## Phase 1 — Core Platform (Week 3–6)

**Goal:** Multi-tenant foundation every other module depends on.

**Django apps:** `core`, `tenants`, `users`, `subscriptions`

| Feature | Details |
|---|---|
| Authentication | JWT login (SimpleJWT), refresh tokens, password reset, PIN login for POS |
| Tenants | `Restaurant` model, Root-only creation, activate/suspend |
| Plans | `Plan` model (max_branches, max_users, modules), assign/upgrade/downgrade |
| Branch control | `Branch` model, plan-limit check, `can_create_branch` flag, `extra_branch_limit` override by Root |
| RBAC | Roles + permissions per module, branch-level data scoping |
| Tenant isolation | Middleware/queryset mixin so users only see their own restaurant/branch data |
| Module gating | API blocks modules not included in the restaurant's plan |
| Subscription billing | Plan expiry, renewal, invoice, grace period, auto-suspend |
| Root panel | Restaurants list, plans, usage stats, overrides |
| Audit log | Who did what, when (create/update/delete) |

**Key APIs:** `/api/auth/`, `/api/root/restaurants/`, `/api/root/plans/`, `/api/branches/`, `/api/users/`, `/api/roles/`
**Deliverables:** Working login, Root → Restaurant → Branch flow with limits, Swagger docs
**Exit criteria:** Owner on "Starter" plan cannot create a 2nd branch; Root override works; data isolation tests pass

---

## Phase 2 — OMS / POS (Week 7–12)

**Goal:** Restaurant can take orders and bill customers — the core money-maker.

**Django apps:** `menu`, `orders`, `tables`, `payments`, `kitchen`

| Feature | Details |
|---|---|
| Menu | Categories, items, variants (size), add-ons/modifiers, branch-wise price & availability, images |
| Tables | Floor/area, table layout, status (free/occupied/reserved), merge/transfer table |
| Orders | Dine-in, Takeaway, Delivery; hold/resume; edit; cancel with reason |
| KOT & Kitchen Display | Auto KOT print, real-time KDS via Django Channels, order status (new → cooking → ready → served) |
| Billing | Discounts (%/flat), service charge, VAT/tax, split bill, merge bill, reprint |
| Payments | Cash, card, mobile wallet, mixed payment, due/credit |
| Shift / Cash register | Open shift with float, close shift, cash reconciliation, X/Z reports |
| Printing | Thermal printer (receipt + KOT) support |
| Online orders | API ready for website/food-delivery integration |

**Apps in this phase:** Desktop POS (Flutter Windows) v1, Kitchen Display screen
**Deliverables:** Full order → kitchen → bill → payment flow
**Exit criteria:** Pilot restaurant runs a full day of sales on RMS

### 🚀 MVP Release — Week 12
Core Platform + OMS/POS + Desktop POS → deploy to 1–2 pilot restaurants, collect feedback.

---

## Phase 3 — Inventory (Week 13–17)

**Django apps:** `inventory`, `purchases`, `suppliers`

| Feature | Details |
|---|---|
| Items & units | Raw materials, units + unit conversion (kg ↔ g, litre ↔ ml) |
| Recipes (BOM) | Link each menu item to ingredients & quantities |
| Auto-deduction | Stock reduces automatically on every sale (via order signals) |
| Suppliers | Supplier list, contact, payable balance |
| Purchase | Purchase requisition → Purchase Order → GRN (goods received) → Purchase return |
| Stock movements | Stock in/out ledger, adjustment, wastage/spoilage with reason |
| Stock transfer | Branch → Branch and Central store → Branch (Pro plan+) |
| Alerts | Low stock, expiry date alerts |
| Valuation | FIFO / weighted average cost, food cost % per item |
| Stock count | Physical count vs system, variance report |

**Exit criteria:** Selling 1 burger reduces bun, patty, cheese correctly; purchase increases stock

---

## Phase 4 — Accounts (Week 18–22)

**Django apps:** `accounts`, `expenses`

| Feature | Details |
|---|---|
| Chart of accounts | Default template per restaurant, editable |
| Double-entry ledger | Journal entries, voucher types (payment, receipt, journal, contra) |
| Auto-posting | Sales, purchases, payroll, expenses post journals automatically |
| Expenses | Rent, utilities, petty cash, with approval flow |
| Cash & Bank | Bank accounts, deposits, reconciliation |
| Receivable / Payable | Customer due, supplier payable, aging |
| Tax / VAT | VAT collected/paid reports |
| Financial reports | Trial balance, Profit & Loss, Balance Sheet, Cash flow — branch-wise + consolidated |
| Period closing | Month/year close, lock old entries |

**Exit criteria:** One day's sales + purchases produce a correct, balanced Trial Balance

---

## Phase 5 — HRM & Payroll (Week 23–26)

**Django apps:** `hrm`, `payroll`

| Feature | Details |
|---|---|
| Employees | Profile, documents, designation, department, branch, joining date |
| Shifts & Roster | Shift definitions, weekly roster per branch |
| Attendance | Mobile app check-in (GPS/QR) or biometric device import; late/early reports |
| Leave | Leave types, apply/approve, balance |
| Payroll | Salary structure, allowances, deductions, overtime, advance/loan, monthly run |
| Payslips | PDF payslip, bank sheet export |
| Accounting link | Payroll auto-posts to Accounts |

**Exit criteria:** Monthly payroll runs correctly from attendance data and posts to accounts

---

## Phase 6 — CRM & Loyalty (Week 27–29)

**Django apps:** `crm`, `loyalty`

| Feature | Details |
|---|---|
| Customers | Profile by phone, order history, favourite items, total spend |
| Loyalty | Earn/redeem points, membership tiers |
| Coupons & offers | Promo codes, happy hour, combo offers |
| Feedback | Rating after order (SMS/QR link) |
| Campaigns | SMS / email campaigns, birthday/anniversary offers (Celery scheduled) |
| Reservations | Table booking with reminders |

**Exit criteria:** Customer earns points at POS and redeems them on next order

---

## Phase 7 — Mobile & Desktop Apps (Flutter, parallel Week 5–29)

All apps use the same Django REST API.

| App | Platform | Users | Key features | Ready by |
|---|---|---|---|---|
| **POS Desktop** | Windows | Cashier | Billing, tables, KOT print, **offline mode** (SQLite + sync) | Week 12 |
| **Kitchen Display** | Android tablet / Desktop | Chef | Live orders, status update | Week 12 |
| **Waiter App** | Android / iOS | Waiter | Take order at table, send KOT, table status | Week 16 |
| **Owner / Manager App** | Android / iOS | Owner | Live sales, branch comparison, stock alerts, approvals | Week 24 |
| **Staff App** | Android / iOS | Employees | Attendance check-in, leave, payslip | Week 27 |
| **Customer App** *(optional)* | Android / iOS | Customers | Menu, online order, loyalty points | Week 29+ |

---

## Phase 8 — Reports & Dashboards (Week 28–30)

- Owner dashboard: today's sales, orders, top items, branch comparison
- Sales: by item, category, hour, waiter, payment method
- Inventory: stock value, consumption, wastage, food cost %
- Accounts: P&L, expenses breakdown
- HRM: attendance, payroll summary
- Export to PDF / Excel, scheduled email reports (Celery)

---

## Phase 9 — QA, Security & Launch (Week 30–32)

- Unit + API tests (target ≥ 80% coverage on core, orders, inventory, accounts)
- Tenant data-isolation & permission tests
- Load test (e.g. 50 branches, 500 concurrent POS users)
- Security: OWASP checks, rate limiting, HTTPS, encrypted backups
- UAT with pilot restaurants
- Production deploy: Docker + Nginx + PostgreSQL + Redis, daily backups, monitoring (Sentry)
- Training material, user manual, video tutorials
- App store / Play store submission

**Deliverables:** Production release v1.0

---

## Post-Launch (Ongoing)

- Bug fixes & support (SLA)
- Payment gateway & food-delivery platform integrations
- Multi-language, multi-currency
- AI sales forecasting & smart stock reorder

---

## Django Project Structure (target)

```
rms/
├── PROJECT_PHASES.md
├── README.md
├── backend/
│   ├── manage.py
│   ├── config/                # settings, urls, asgi (Channels), celery
│   └── apps/
│       ├── core/              # ✅ base models, tenant scoping, permissions, audit log
│       ├── users/             # ✅ User, Role, JWT + PIN login
│       ├── tenants/           # ✅ Restaurant, Branch (plan limits)
│       ├── subscriptions/     # ✅ Plan, Subscription, Invoice
│       ├── menu/
│       ├── tables/
│       ├── orders/            # OMS
│       ├── kitchen/           # KOT, KDS (websocket)
│       ├── payments/
│       ├── inventory/
│       ├── purchases/
│       ├── suppliers/
│       ├── accounts/
│       ├── expenses/
│       ├── hrm/
│       ├── payroll/
│       ├── crm/
│       ├── loyalty/
│       └── reports/
├── apps_flutter/              # POS desktop, waiter, owner, staff apps
└── web/                       # React web admin
```

## Progress

| Phase | Status |
|---|---|
| 1. Core Platform | ✅ Backend API done (auth, roles, restaurants, branches with plan limits, plans, subscriptions, invoices, audit log, 44 tests). Web admin screens still to build. |

## Team

| Role | Count |
|---|---|
| Project Manager | 1 |
| Django Backend Developer | 2 |
| Flutter Developer (Mobile + Desktop) | 2 |
| React Developer (Web Admin) | 1 |
| UI/UX Designer | 1 (Phase 0–2 full time, then part time) |
| QA Engineer | 1 |

## Milestones & Payment Points (suggested)

| Milestone | Week | % |
|---|---|---|
| M1 — Design sign-off | 2 | 10% |
| M2 — Core Platform done | 6 | 15% |
| M3 — MVP live (POS) | 12 | 25% |
| M4 — Inventory + Accounts | 22 | 20% |
| M5 — HRM + CRM + Apps | 29 | 20% |
| M6 — Production launch | 32 | 10% |
