# RMS: Restaurant Management System

Multi-tenant restaurant SaaS: **Root → Restaurant → Branch → Staff**, with subscription plans that limit branches and users.
Phase plan: [PROJECT_PHASES.md](PROJECT_PHASES.md)

```
rms/
├── PROJECT_PHASES.md
├── deploy/                  # Docker, docker-compose, Nginx, .env template (Phase 9)
├── docs/                    # user manual, deploy guide
├── tools/                   # print agent for branch printers, load test
└── backend/                 # Django + DRF API and the web app
    ├── config/              # settings, urls
    └── apps/
        ├── core/            # audit log, permissions, tenant scoping, plan-limit error
        ├── users/           # custom User, roles, JWT + PIN login
        ├── tenants/         # Restaurant, Branch (plan limits)
        ├── subscriptions/   # Plan, Subscription, Invoice, billing rules
        ├── menu/            # categories, items, variants, modifiers, branch price/availability
        ├── tables/          # floor areas, tables, live status
        ├── shifts/          # cash register shifts, cash in/out, X/Z reports
        ├── orders/          # orders, KOTs, billing, payments, printing, websocket, online-order API
        ├── inventory/       # units, stock items, recipes, stock ledger, transfers, stock counts, alerts
        ├── purchases/       # suppliers, purchase orders, goods received, returns, supplier payments
        ├── integrations/    # webhooks, SMS / WhatsApp providers, print queue + agent, data export, AI helpers
        └── web/             # web app: plain HTML + CSS + JavaScript pages served at /app/
```

The Flutter mobile and desktop apps (`apps_flutter/`) come after the web app.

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

- Web app: http://127.0.0.1:8000/app/ (the site root redirects there)
- Swagger API docs: http://127.0.0.1:8000/api/docs/
- Django admin: http://127.0.0.1:8000/admin/
- Tests: `.venv\Scripts\python manage.py test apps`
- Daily job (cron / Task Scheduler / Celery beat later): `python manage.py check_subscriptions`

SQLite is used by default. Set `POSTGRES_DB` (and friends) in `.env` to use PostgreSQL.

### Demo data (local only)

```powershell
.venv\Scripts\python manage.py seed_demo
```

Creates a Root account, the restaurant "Demo Kitchen" (Pro plan) with an owner, a manager, a cashier, a waiter, a chef,
a storekeeper, an accountant and an HR officer, a menu with sizes and add-ons, 8 tables, 14 stock items with recipes, two suppliers, a
received purchase order, the chart of accounts with the owner's capital, expenses (one waiting for approval), and HR:
9 employee profiles with salaries, shifts, attendance since the start of last month, leave, a salary advance and last
month's payroll (approved and paid). CRM: loyalty rules and three tiers, 12 customers with real POS sales (points
earned and used, coupon uses), coupons and offers, ratings, a sent campaign and table bookings for today and tomorrow.
Reports: two email schedules (daily sales; monthly P&L, expenses, food cost and payroll) to example.com addresses.
Run it again on an older demo to add the inventory, accounts, HR, CRM and report parts. The usernames, PINs and the shared password are listed at the top of
`backend/apps/web/management/commands/seed_demo.py`. It refuses to run unless `DEBUG` is on.

**Demo sign-in on the website.** In demo mode the main page and the login page show the demo owner, manager,
cashier, waiter and chef with their email (`demo.owner@example.com` and so on) and password, and one click fills in
the sign-in. Demo mode is on while `DEBUG` is on; set `DJANGO_DEMO_LOGIN=true` to show it on a public demo server,
or `false` to hide it. An account is only shown while its password still is the demo password. In demo mode these
shared accounts cannot have their password, PIN, email or username changed or be switched off, so one visitor
cannot lock the others out. Anyone can sign in with an email instead of a username, when one account has it.

## Web app

Plain HTML, CSS and JavaScript (ES modules, no build step, no framework). Django serves one small template per page;
each page's script talks to the same `/api/` the mobile and desktop apps will use.

Three small libraries are bundled in `backend/apps/web/static/web/vendor/` (no internet needed) and applied
automatically by `js/widgets.js`:
- **Select2**: any dropdown with 8+ choices (or marked `data-search`) gets a search box.
- **DataTables**: every list table made by `tableHtml()` can be sorted by clicking a column; long lists get a filter box and pages.
- **flatpickr**: every date field opens a calendar. The value sent to the API stays `YYYY-MM-DD`.

| Page | URL | Who |
|---|---|---|
| Sign in (password or POS PIN) | `/app/login/` | everyone |
| Platform dashboard, restaurants, plans, invoices | `/app/root/…` | Root |
| Dashboard: sales today against last week, by hour, last 14 days, top items, payments, branches, alerts, plan usage | `/app/` | owner, manager, accountant (HR: alerts and plan) |
| Reports index (every report you can open, by group) | `/app/reports/` | owner, manager, accountant, HR |
| One report: period, branch, summary, charts (with a table view), tables, Excel, print / PDF | `/app/reports/<key>/` | depends on the report (see Phase 8) |
| Report emails: daily / weekly / monthly schedules, send now | `/app/reports/schedules/` | owner, accountant |
| POS: tables, menu, order, kitchen ticket, discount, split / merge / move, payment, receipt, shift | `/app/pos/` | owner, manager, cashier, waiter |
| Kitchen display (live New → Preparing → Ready board) | `/app/kitchen/` | owner, manager, chef, waiter |
| Orders, shifts (X/Z reports) | `/app/orders/`, `/app/shifts/` | owner, manager, cashier (waiter: orders) |
| Stock: levels, movements ledger, low-stock and expiry alerts, adjustment / wastage | `/app/stock/` | owner, manager, storekeeper |
| Purchases: purchase orders, goods received, returns | `/app/purchases/` | owner, manager, storekeeper (approve: owner, manager) |
| Suppliers: balance owed, payments, statement | `/app/suppliers/` | owner, manager, storekeeper (pay: owner, manager) |
| Stock items, recipes with food cost %, units | `/app/stock/items/` | owner, manager, storekeeper (recipes: view only) |
| Transfers between branches, stock counts | `/app/stock/transfers/` | owner, manager, storekeeper (finalise count: owner, manager) |
| Menu, tables, branches, staff, settings | `/app/menu/` … `/app/settings/` | owner (manager: own branch) |
| Menu categories → default ingredients; new dish form with its recipe | `/app/menu/` | owner, manager (recipes in the dish form: owner) |
| Accounts overview: sales, profit, cash & bank, dues, VAT | `/app/accounts/` | owner, accountant (manager: own branch) |
| Expenses with approval, pay later | `/app/expenses/` | owner, accountant, manager (approve: owner, accountant) |
| Journal & vouchers (journal, payment, receipt, contra; reverse) | `/app/accounts/journal/` | owner, accountant (manager: view own branch) |
| Cash & bank: balances, deposits, bank reconciliation | `/app/accounts/bank/` | owner, accountant |
| Financial reports: P&L, balance sheet, trial balance, cash flow, VAT, customer / supplier dues, ledger | `/app/accounts/reports/` | owner, accountant (manager: own branch) |
| Chart of accounts, lock date, year-end closing | `/app/accounts/chart/` | owner, accountant |
| Employees: profile, documents, leave balance | `/app/hr/` | owner, HR (manager: own branch) |
| Attendance: daily board, monthly summary, late & early report, device import, check-in places (GPS + QR code) | `/app/hr/attendance/` | owner, HR (manager: own branch; import: owner, HR) |
| Shift roster: weekly grid, copy last week | `/app/hr/roster/` | owner, HR (manager: own branch) |
| Leave requests: approve / reject | `/app/hr/leave/` | owner, HR (manager: own branch) |
| HR setup: shifts, leave types, holidays, departments, designations, rules | `/app/hr/setup/` | owner, HR |
| Payroll: monthly runs, payslips (print / PDF), bank sheet, salaries, advances & loans | `/app/payroll/` | owner, HR |
| My HR: check in / out, my attendance, leave balance and requests, my payslips | `/app/me/` | every staff member with an employee profile |
| Customers & loyalty overview: customers, points owed, rating, tiers, top customers | `/app/crm/` | owner, manager |
| Customers: search, profile, orders, favourite items, points history | `/app/crm/customers/` | owner, manager, cashier (add / take points: owner, manager) |
| Reservations: day list, new booking, confirm / seat / done / no-show / cancel | `/app/crm/reservations/` | owner, manager, cashier |
| Coupons & offers (codes, happy hour, weekday deals, birthday coupons) | `/app/crm/coupons/` | owner, manager (manager: own branch) |
| Campaigns: SMS / email to a customer group, now or scheduled; messages sent | `/app/crm/campaigns/` | owner, manager |
| Feedback: ratings from receipt links | `/app/crm/feedback/` | owner, manager |
| Loyalty setup: points rules, birthday offer, rating link, tiers | `/app/crm/loyalty/` | owner (manager: view) |
| Guest rating page (no sign-in; link printed on the receipt) | `/app/feedback/<code>/` | guests |

Files: `backend/apps/web/templates/web/` (page shells), `backend/apps/web/static/web/css/app.css`,
`backend/apps/web/static/web/js/` (`core.js` has the API client, sign-in and shared helpers; one script per area).
The sidebar groups pages by module (Reports, Sales, Inventory, Accounts, HR & Payroll, Customers, Setup); each module opens and closes,
starts open when you are on one of its pages, and remembers what you opened.
Owners without a fixed branch pick the branch in the top bar; it is sent as the `X-Branch-ID` header.
The POS and kitchen screens update live over the branch websocket and reconnect by themselves.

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

## Phase 2: OMS / POS

**Order flow:** create order (dine-in needs a table) → `send-kot` (one KOT per kitchen station) → add more items →
`discount` → `pay` (cash / card / mobile, call again to split across methods; cash takes `tendered` and gives change)
→ the order completes automatically when fully paid → `receipt`.

| Area | Endpoints |
|---|---|
| Menu | `/api/menu/categories/`, `/api/menu/items/` (+ `branch-setting/`), `/api/menu/modifier-groups/`, `/api/menu/branch-settings/`, `GET /api/menu/pos/` (whole menu for the POS) |
| Tables | `/api/floor-areas/`, `/api/tables/` (+ `set-status/`) |
| Orders | `/api/orders/` (+ `add-items/`, `items/{id}/` PATCH/DELETE, `send-kot/`, `discount/`, `service-charge/`, `pay/`, `complete/`, `cancel/`, `transfer/`, `merge/`, `split/`, `receipt/`) |
| Kitchen | `/api/kots/?status__in=new,preparing` (+ `status/`, `print/`) and websocket `ws://host/ws/branch/<id>/?token=<access JWT>` |
| Shifts | `/api/shifts/open/`, `current/`, `{id}/cash-movement/`, `{id}/close/`, `{id}/report/` |
| Settings | `GET/PATCH /api/pos-settings/` (VAT, service charge, cashier discount limit, credit sales, receipt texts) |
| Online orders | `/api/integration-keys/` (owner, plan with `api`), then `X-API-Key`: `GET /api/integrations/menu/`, `POST /api/integrations/orders/`, `GET /api/integrations/orders/<external_ref>/` |

**Rules:**
- Prices exclude VAT. VAT uses each item's own rate, or the restaurant's default rate if the item has none, and is charged on the amount after discount. The service charge is a % of the amount after discount and applies to dine-in orders only, unless the POS settings say otherwise.
- Items not yet sent to the kitchen can be edited or removed. Once sent, an item can only be voided, by a manager or the owner, with a reason.
- Cashiers can give discounts up to the limit in POS settings (default 10%); bigger discounts need a manager or the owner. Waiters cannot give discounts or take payments.
- Taking a payment or closing an order needs an open shift. Shift close compares the counted cash with opening float + cash sales + cash in − cash out.
- An order with payments cannot be cancelled (refunds come later). Cancelling an order that is already in the kitchen needs a manager or the owner.
- Order numbers (`0001`) and KOT numbers (`K0001`) restart every day per branch. The owner chooses a branch with the `X-Branch-ID` header.
- Receipt and KOT endpoints return plain text for 80 mm thermal printers; the desktop POS sends it to the printer.
- Live events need Redis (`REDIS_URL`) in production. Without it they only reach clients connected to the same server process.

## Phase 3: Inventory

**Purchase flow:** storekeeper drafts a purchase order (requisition) → manager or owner `approve`s it → `receive` the goods,
all at once or in parts (each delivery is a goods received note, GRN) → stock goes up and the supplier is owed more →
`purchase-returns` send goods back → `supplier-payments` pay the supplier. Goods can also be received without an order.

**Sales:** when an order is completed (fully paid), each item's recipe is taken out of the branch's stock.

| Area | Endpoints |
|---|---|
| Units | `/api/inventory/units/` (built-in g, kg, ml, l, pcs, dozen; add your own, e.g. "Sack (25 kg)") |
| Stock items | `/api/inventory/items/` (+ `categories/`); `quantity`, `avg_cost`, `stock_value`, `stock_status` are for the current branch |
| Ledger | `GET /api/inventory/movements/`, `POST /api/inventory/adjust/` (opening, adjustment ±, wastage) |
| Overview | `GET /api/inventory/summary/?days=7` (stock value, low stock, expiring batches), `GET /api/inventory/food-cost/` |
| Recipes | `/api/inventory/recipes/` and `POST /api/inventory/recipes/set/` (replace one menu item's or add-on's recipe) |
| Category defaults | `GET /api/inventory/category-ingredients/?category=` and `POST /api/inventory/category-ingredients/set/` (default ingredients of a menu category) |
| Transfers | `/api/inventory/transfers/` (+ `send/`, `receive/`, `cancel/`), `GET /api/inventory/branches/` |
| Stock counts | `/api/inventory/counts/` (+ `entries/`, `finalize/`, `cancel/`) |
| Purchasing | `/api/suppliers/` (+ `statement/`), `/api/supplier-payments/`, `/api/purchase-orders/` (+ `approve/`, `cancel/`, `receive/`), `/api/goods-receipts/`, `/api/purchase-returns/` |

**Rules:**
- Each item is counted in one stock unit (g, ml or pcs). Purchases, recipes and adjustments may use any unit of the same kind and are converted.
- Cost is the weighted average per branch. Each purchase updates the average; everything that goes out (sales, wastage, transfers, returns) leaves at the current average.
- Recipe lines can apply to every size or to one size; add-ons can have their own recipe (Extra cheese → 20 g cheddar).
- Each menu category can have default ingredients (Burgers → bun, beef, cheddar), with an optional suggested quantity.
  A new dish starts its recipe with its category's defaults (they change when you pick another category), and the
  ingredient dropdown lists them first. Only the dish's own recipe is used for stock; the defaults are a starting point.
- Sales may take stock below zero (the sale has already happened); it then shows as low stock. Wastage, returns and transfers cannot take more than is in stock.
- Items marked "track expiry" need an expiry date when received. Stock leaves the batch that expires first.
- Stock counts are blind: the system quantity is taken when the count is finalised, and only counted lines change stock.
- Transfers: the sending branch creates and sends (stock leaves at once); the receiving branch receives. Cancelling a sent transfer puts the stock back. Any plan with two or more branches can use them.
- Storekeepers draft orders, receive goods, record wastage and count stock. Approving orders, paying suppliers, editing recipes and finalising counts need a manager or the owner.

## Phase 4: Accounts

Double-entry books. Every journal entry balances (debits = credits) and belongs to a branch or to the head office,
so every report can be run for one branch or for the whole restaurant. The default chart of accounts (cash, bank,
inventory, VAT, payables, sales, cost of food, rent, salaries...) is created the first time the books are opened.

**Automatic postings** (one entry per document; `POST /api/accounts/sync/` posts anything missing, e.g. after the
Accounts module is added to a plan):

| Document | Entry |
|---|---|
| Completed order | Cash / card / wallet / customer due **Dr** · sales, service charge, VAT **Cr** · discount **Dr** |
| Its recipe stock | Cost of food sold **Dr** · inventory **Cr** |
| Goods received / returned | Inventory **Dr** · supplier payable **Cr** (reverse for returns) |
| Supplier payment | Supplier payable **Dr** · cash / bank **Cr** |
| Supplier opening balance | Opening balances **Dr** · supplier payable **Cr** |
| Opening stock, adjustment, wastage, count difference, transfer | Inventory against opening balances / stock adjustments / wastage / stock in transit |
| Closed shift | Cash short or over; drawer cash-in / cash-out against petty cash |
| Approved expense | Expense + VAT paid **Dr** · cash / bank, or expenses payable when not paid yet **Cr** |
| Customer due received | Cash / bank **Dr** · customer dues **Cr** |

A failed automatic posting never blocks the sale or purchase: it is logged and the sync posts it later. Payroll
postings are listed in Phase 5 below.

| Area | Endpoints |
|---|---|
| Chart of accounts | `/api/accounts/chart/` (system accounts used by postings cannot be deleted or change type) |
| Journal | `/api/accounts/entries/` (filters `date_from`, `date_to`, `voucher_type`, `account`, `auto`, `branch=all\|hq\|<id>`; `reverse/`) |
| Customer dues | `/api/accounts/due-collections/` (receive money for orders closed on credit) |
| Suppliers | `POST /api/accounts/pay-supplier/` (same record as Purchases → pay, with the account paid from) |
| Bank | `POST /api/accounts/reconcile/` (tick statement lines as cleared) |
| Expenses | `/api/expenses/` (+ `approve/`, `reject/`, `pay/`) |
| Closing | `GET/PATCH /api/accounts/books/` (lock date, financial year start), `POST /api/accounts/close-year/` |
| Reports | `GET /api/accounts/reports/<name>/` with `trial-balance`, `profit-loss` (`by_branch=1`), `balance-sheet`, `cash-flow`, `vat`, `ledger` (`account=`), `receivables`, `payables`, `summary`; `from`/`to` or `as_of`, `branch=all\|<id>` |

**Rules:**
- Manual vouchers: payment must credit a cash / bank / wallet account, receipt must debit one, contra moves money between them only.
- Automatic entries cannot be edited or deleted; reverse them (the opposite entry) and post a correction. Manual entries can be edited until reversed.
- Entries dated on or before the lock date cannot be added, changed or deleted. Only the owner can move the lock date back.
  Automatic postings that fall in a closed period are dated the first open day.
- Year-end closing moves each branch's income and expenses into retained earnings and locks the year; P&L leaves closing entries out.
- Expenses recorded by a manager wait for the owner or an accountant. Approval posts them; rejected ones post nothing.
- Cash flow is the direct method: each entry that moves cash, bank or wallet money is split over its other accounts,
  whose cash-flow section (operating, investing, financing) decides where it shows.

## Phase 5: HRM & Payroll

Employees (with or without a login), their shifts and attendance, leave, and a monthly payroll computed from that
attendance and posted to the books.

**A day's plan** is the roster entry for that day, else the employee's usual shift and weekly day off; public
holidays are paid days off. **Attendance** comes from the app (check-in within the branch's GPS radius, or by
entering the branch code), a biometric device file (`device_id,YYYY-MM-DD HH:MM` per punch; first punch = in,
last = out), or HR. Late = check-in after the shift start plus its grace minutes; overtime = worked time beyond the
shift (from the minimum set in the rules); night shifts belong to the day they start.

**Payslip** (day rate = (basic + allowances) ÷ days in the month):

| Line | How |
|---|---|
| Earned | gross + overtime (fixed rate, or hourly basic × multiplier) + bonus − days not yet joined / after leaving − absent and unpaid-leave days − 1 day per N late days |
| Net pay | earned − fixed deductions (tax, provident fund...) − advance / loan installment − other deduction (never below 0) |

**Postings** (one entry per branch, so branch P&L carries its own staff cost):

| Step | Entry |
|---|---|
| Advance / loan given | Staff advances **Dr** · cash / bank **Cr** |
| Payroll approved | Salaries & wages **Dr** earned · salaries payable **Cr** net · staff advances **Cr** installments · payroll deductions payable **Cr** fixed + other deductions |
| Payroll paid | Salaries payable **Dr** · cash / bank **Cr** |

| Area | Endpoints |
|---|---|
| Setup | `/api/hrm/departments/`, `designations/`, `shifts/`, `leave-types/`, `holidays/`, `GET/PATCH /api/hrm/settings/` (rules) |
| Employees | `/api/hrm/employees/` (filters `status`, `department`, `branch=all\|hq\|<id>`, `search`; `documents/` upload, `leave_balance/`) |
| Roster | `GET/POST /api/hrm/roster/` (`week=`), `POST /api/hrm/roster/copy-week/` |
| Attendance | `/api/hrm/attendance/` (`date_from`, `date_to`, `late=true`, `early=true`), `day/`, `month/`, `manual/`, `import/`; `GET/PUT /api/hrm/check-points/` (GPS + QR per branch) |
| Leave | `/api/hrm/leave/` (+ `approve/`, `reject/`, `cancel/`) |
| Self-service | `GET /api/hrm/me/`, `POST me/check-in/`, `me/check-out/` (`latitude`+`longitude` or `qr`), `GET me/attendance/`, `POST me/leave/`, `me/leave/<id>/cancel/`, `GET me/payslips/<id>/` |
| Payroll | `/api/payroll/salaries/`, `loans/`, `runs/` (+ `payslips/`, `recalculate/`, `approve/`, `pay/`, `bank-sheet/?as=csv`), `payslips/` (`PATCH` bonus / other deduction on a draft) |

**Rules:**
- Managers handle the roster, attendance and leave of their own branch; HR and the owner handle everyone, salaries and payroll.
- Self-service works for any role when the plan includes HRM and the login is linked to an employee profile. Nobody approves their own leave (except the owner).
- Leave counts only working days; a leave type with a yearly limit cannot be over-booked (pending requests count).
- One payroll run per month per branch (or one for everyone). A draft can be recalculated after attendance changes
  (HR's bonus and other deductions are kept) or deleted; approving freezes the payslips, recovers loan installments and posts.
- Payslips print from the browser (Print / save as PDF); the bank sheet lists employees paid by bank transfer.

## Phase 6: CRM & Loyalty

One `crm` app holds customers, loyalty points, coupons, ratings, campaigns and table bookings (the plan named a
separate `loyalty` app; points need the customer row in the same transaction, so they live together).

**At the POS** the cashier opens **Loyalty / coupon** on an order: enter the phone (found, or added with the name),
use points (up to the most allowed, shown), type a coupon code or tap an offer that applies now. An order saved with
a phone number is linked to its customer by itself. Totals show manual discount, coupon and points on separate lines.

**When the bill is paid** (never before, so a cancelled order costs nothing):
- the points used come off the balance, and points are earned on what was paid for food:
  `(subtotal − all discounts) ÷ spend per point × tier multiplier`, rounded down;
- visits, total spend, last visit and the tier are updated; the coupon use is counted;
- a rating link is made and printed on the receipt with the points earned and the balance.

A failure in this step is logged and never blocks the sale.

**In the books** coupons and points are part of the order's discount, so they post to *Sales discounts*
(no new accounts). Points owed are a count on the customer; they are not booked as a liability.

| Rule | Default |
|---|---|
| Earn | 1 point per 100 spent, × the tier multiplier |
| Use | from 50 points; 1 point = 1; at most 50% of the bill |
| Coupon checks | active, dates, weekdays, time window (happy hour, also across midnight), branch, own customer, total uses, uses per customer, minimum bill |
| Cashier's own discount limit | counts only the manual discount, not coupons or points |

| Area | Endpoints |
|---|---|
| POS | `POST /api/orders/<id>/customer/` (`phone`, `name`; empty phone removes), `coupon/` (`code` or `offer`; neither removes), `redeem/` (`points`; 0 stops), `GET offers/` (offers valid now + most points usable) |
| Customers | `/api/crm/customers/` (`search`, `tier`; `lookup/?phone=`, `<id>/history/`, `<id>/adjust-points/`) |
| Loyalty | `/api/crm/tiers/`, `GET/PATCH /api/crm/settings/`, `GET /api/crm/overview/` |
| Coupons | `/api/crm/coupons/` (`kind=coupon\|offer\|personal`, `active=true`) |
| Feedback | `/api/crm/feedback/` (+ `summary/`); public: `GET/POST /api/public/feedback/<code>/` (no sign-in) |
| Campaigns | `/api/crm/campaigns/` (+ `preview/`, `send/` with optional `scheduled_at`, `unschedule/`), `/api/crm/messages/` |
| Reservations | `/api/crm/reservations/` (`date=YYYY-MM-DD`, `status`; `status/` to confirm / seat / complete / cancel / no-show) |
| Jobs | `POST /api/crm/run-jobs/` or `python manage.py run_crm_jobs` |

**Scheduled work:** run `python manage.py run_crm_jobs` every 15–60 minutes (Task Scheduler / cron; Celery later).
It sends campaigns that are due, birthday coupons (one personal coupon + SMS per customer per year) and booking
reminders (`reminder_hours` before). SMS go through `SMS_BACKEND` (`console` = written to the log in development;
set a dotted path to your gateway function in production); email uses Django's email settings. Rating links use
`PUBLIC_BASE_URL` when set. Only customers who agreed to offers get campaigns and birthday messages.

**Rules:** cashiers look up customers and take bookings; owners and managers run coupons, campaigns, ratings and
tiers (a manager's coupons are for their own branch); only the owner changes the loyalty rules. A table can't be
booked twice for overlapping times. Without CRM in the plan the POS works as before and no customers are kept.

## Phase 8: Reports & dashboards

All reports live in one registry (`backend/apps/reports/services.py`, more in `extra.py`). Each one returns the same
shape (headline figures, charts, tables), so the same code draws it on screen, writes the Excel file and the email.
The **Reports** menu is built from the list the server sends with the signed-in user (`reports` in `/api/auth/me/`),
so everyone sees only the reports their plan and role allow; each report has its own page.

| Group | Reports | Who |
|---|---|---|
| Sales | Sales summary, bills register, items & categories, hours & weekdays, order types & tables, staff sales, payment methods, discounts / voids / cancellations, VAT & service charge, customer dues, branch comparison | owner, manager, accountant (staff sales: owner, manager; branch comparison: owner, accountant) |
| Purchases | Purchase summary, by supplier, by item & price, purchase orders, purchase returns, supplier dues & ageing | owner, manager, accountant (supplier dues: owner, accountant) |
| Inventory | Stock value, food cost & usage, wastage, reorder list & expiry | owner, manager, accountant |
| Finance | Profit & loss, expenses | owner, manager, accountant |
| Customers | Customers & visits, ratings, coupons & points | owner, manager |
| HR | Attendance, payroll (by month), leave | owner, HR (attendance and leave: manager too; payroll: accountant too) |

**Period and branch:** today, yesterday, this / last week, this / last month, last 30 days, this year or custom (at most
one year). HR reports pick a month (payroll opens on the latest approved run). Stock value, reorder list and supplier dues
show the position now. Branch staff always get their own branch; owners can choose a branch or all branches.
A report needs `reports` in the plan and the module it reads (e.g. purchases need `inventory`). The dashboard works on
every plan.

**Excel and PDF:** *Excel* downloads a real `.xlsx` (a Summary sheet, then one sheet per table, numbers as numbers),
written without extra packages. *Print / PDF* prints the report with every row (choose "Save as PDF").

**Email schedules:** each schedule sends some reports every day (yesterday), week (last Monday–Sunday) or month (last
month) at a chosen hour, with the Excel files attached. Run `python manage.py send_report_emails` every hour (Task
Scheduler / cron); each period is sent once, and an error is kept on the schedule instead of stopping the others.
Emails go through `EMAIL_BACKEND` (the console in development).

| Area | Endpoints |
|---|---|
| Reports | `GET /api/reports/` (what you can open), `GET /api/reports/<key>/?from=&to=&branch=<id>\|all&month=YYYY-MM`, add `&export=xlsx` for the Excel file |
| Dashboard | `GET /api/reports/dashboard/?branch=<id>\|all` |
| Email schedules | `/api/reports/schedules/` (+ `send-now/`) |

## Bangla and English

Every screen of the web app works in **English** or **বাংলা**. Pick the language with the 🌐 switch in the top bar
(or on the sign-in page). The choice is saved on the person's profile (`language` on `/api/auth/me/`), so it follows
them to every device; owners can also set it for a staff member in the staff form. Numbers stay in Latin digits.

**How it works:** pages are written in English. `static/web/js/i18n.js` loads `static/web/i18n/bn.json` and
translates the page as it is drawn — menus, titles, buttons, forms, tables, charts, messages and the labels that come
from the server (statuses, roles, report labels, the default chart of accounts). Names people type (menu items,
customers, suppliers) stay as they are. Dates get Bangla month and day names, and the calendar is in Bangla.
Excel downloads use the person's language, and each report email schedule has its own language
(`apps/reports/i18n.py` reads the same dictionary).

**Adding text:** put the English text and its Bangla in `bn.json`: under `texts` for fixed text, under `patterns`
for text with numbers or names in it (`"{0} seats": "{0} আসন"`). Text the browser shows that is missing from the
dictionary simply stays in English. Mark an element `translate="no"` to keep it as it is; use `t("…")` from
`core.js` for text that never reaches the page (e.g. `confirm()`). The test `LanguageTests` checks the dictionary.

## Payments

**At the POS.** Every restaurant has its own list of payment methods: Settings → Payment methods.
- It starts with Cash, Card, bKash, Nagad, Rocket and Bank transfer.
- The owner can add more (Upay, Visa / Master, City Bank card…), rename them, change their order, or turn them off. A method already used can't be deleted, only turned off.
- Each method has a **kind** (cash, card, mobile wallet, bank transfer, other). Only cash methods count toward the cash drawer.
- Each method can have an **account** in the books. If none is set, the money goes to the default account for its kind.
- A method can require the **transaction / slip id**, which the cashier then has to type in (on by default for bKash, Nagad, Rocket and bank transfers).
- The id is printed on the receipt.
- Shift reports, the Payment methods report, Staff sales and the dashboard show each method by name.
- API: `GET/POST /api/payment-methods/`. To pay, send `POST /api/orders/{id}/pay/` with `{"payment_method": id, "amount", "reference"}`. Older apps can still send only `{"method": "card"}`; the first method of that kind is used.

**Paying the plan online.** Owners can pay subscription invoices online: Settings → Subscription invoices → **Pay online**.
1. RMS records the attempt and sends the owner to the gateway.
2. The gateway sends the owner back, and its server also calls our IPN.
3. RMS asks the gateway's own server to confirm the payment. It checks the transaction, the amount and the currency before marking the invoice paid and extending the subscription. Nothing posted to the return or IPN link is trusted on its own.
4. A restaurant whose subscription has expired can still pay.
5. Root sees every attempt on the Invoices page under **Online (n)**.

| Setting (`.env`) | Meaning |
|---|---|
| `PAYMENT_GATEWAY` | `sslcommerz`, `test` (development only; a pretend checkout page, no money moves) or empty (off: invoices are paid by transfer and marked paid by Root) |
| `SSLCOMMERZ_STORE_ID`, `SSLCOMMERZ_STORE_PASSWORD` | From your SSLCommerz merchant panel (bKash, Nagad, Rocket, cards, net banking) |
| `SSLCOMMERZ_SANDBOX` | `true` for their test system, `false` for live payments |
| `PAYMENT_CURRENCY` | `BDT` |
| `SITE_URL` | Public https address of this site, used in the return and IPN links |

In development, `PAYMENT_GATEWAY` defaults to `test`.

## Phase TB1: QR table ordering

Every table has its own QR code. Print them all from **Setup → Tables → QR codes to print** (cards in English and Bangla), or one at a time with **QR** on a table's row.

Guests scan the code and get a phone page at `/app/t/<token>/`. No sign-in or app is needed, and it works in Bangla or English. On it they can:
- see the branch's menu (prices, sizes, extras, photos);
- build a basket and send it;
- follow it as it goes: waiting → sent to the kitchen → cooking → ready → served;
- press **Call waiter** or **Ask for the bill**.

**At the POS** a red **🔔 Guests** button appears, the table tile gets a bell, and a short beep plays. Staff can:
- **Accept & send to kitchen**: the items go on the table's open bill (or a new one, source "QR table order") and only those items get a kitchen ticket;
- **Reject** with a reason, which the guest sees;
- mark a call **Done**.

**Settings → POS & receipts** controls what guests may do:
- see the menu and order / only see the menu / nothing;
- send guest orders to the kitchen at once, with no staff check;
- whether guests may call a waiter or ask for the bill.

When the plan has expired, the page shows the menu only.

**Safety**
- The link holds a random token per table. Use **New link** on a table to retire a printed code.
- Prices are always worked out on the server.
- A table can have at most 5 unconfirmed orders.
- At most 20 of one item and 30 lines per order.
- Guest requests are rate-limited per IP address (`GUEST_THROTTLE_RATE`, default `60/min`).

Set `SITE_URL` (e.g. `https://rms.example.com`) on the server so QR codes carry the public address. On localhost they point to localhost, which a phone cannot open.

QR images are made in `apps/core/qrcode.py` (no extra packages). Its tests read every code back and check the Reed-Solomon codes.

API:
- Guests: `GET /api/public/table/<token>/`, `POST /api/public/table/<token>/orders/`, `GET /api/public/table/<token>/orders/?refs=`, `POST /api/public/table/<token>/call/`.
- Staff: `/api/guest-orders/` (`accept`, `reject`), `/api/table-calls/` (`done`), `/api/tables/qr-codes/`, `/api/tables/{id}/new-qr/`.
- Live events on the branch websocket: `guest.order`, `table.call`.

## Phase TB2: Online order site

Each restaurant gets its own ordering website at `/r/<restaurant-slug>/`. It works on phones and computers, in Bangla or English.

**What customers do**
- Choose a branch (when there are several) and **Takeaway** or **Delivery**. For delivery they pick their area, which sets the delivery fee, any minimum order and the usual delivery time.
- Order from the branch's menu (sizes, extras, notes). Checkout shows the full bill: VAT, service charge if it applies to takeaway, and the delivery fee.
- Pay **cash on delivery / at pickup**, or **online** (bKash, Nagad, Rocket, cards through SSLCommerz).
- Follow the order at `/r/<slug>/order/<ref>/`: received → preparing → ready → done, with an expected time.
- Ordering is closed outside the branch's opening hours, on its closed days, or while the branch has paused orders.

**What staff do**
- New orders show in the POS under **🔔 Guests** with a beep. **Accept & send to kitchen** turns one into a normal takeaway / delivery order (source "Online order site") and prints its kitchen ticket.
- A prepaid order stays open, marked paid, so it can be cooked and handed over. The cashier closes it with **Close order (paid)**.
- **Reject** takes a reason the customer sees. Rejecting a prepaid order marks it *refund due*. Give the money back from the gateway's panel, then press **Mark refunded**.
- **Sales → Online store** has three tabs:
  - **Orders**: all orders from the site.
  - **This branch**: takeaway / delivery on or off, opening hours (closing after midnight is allowed), holidays, delivery areas, and **Pause 15 / 30 / 60 min** for busy times. Cashiers can pause too.
  - **Settings & brand** (the owner edits):
    - turn the site on or off, auto-accept, minimum order, usual preparation time;
    - cash and/or online payment;
    - the restaurant's **own SSLCommerz store id and password**, so the money goes to the restaurant, not to the platform. The password is never sent back to the browser.
    - tagline, brand colour, banner, about text, logo and cover photo;
    - the site link with a QR code for flyers.

**Payments**
- The browser coming back from the gateway is never trusted. The payment counts only after SSLCommerz's validation server confirms the amount, currency and our transaction id.
- The IPN (`/api/public/store-pay/ipn/`) settles payments even when the customer closes the tab.
- Unpaid online orders expire after 30 minutes.
- While `DEBUG` is on and no SSLCommerz account is set, a **test gateway** page stands in (no real money).

**Books and reports**
- The order's new `delivery_fee` is added to its total (it is not discounted or taxed). It is posted to *Other income* and printed on the receipt.
- Online payments use the *online receivable* account.

**Safety**
- Prices are always worked out on the server.
- A phone number can have at most 3 orders waiting.
- At most 20 of one item and 30 lines per order.
- Public endpoints use the `guest` rate limit.

API:
- Public: `GET /api/public/store/<slug>/`, `GET …/menu/?branch=`, `POST …/quote/`, `POST …/orders/`, `GET …/orders/<ref>/`; payment returns at `/api/public/store-pay/…`.
- Staff: `/api/web-orders/` (`accept`, `reject`, `refunded`), `/api/store/settings/`, `/api/store/branch/` (GET / PATCH, POST `{minutes}` to pause), `/api/store/zones/`, `/api/store/closures/`.
- Live event: `web.order`.

Not done yet: a logo on printed receipts (receipts are plain text), and a custom domain per restaurant.

## Phase TB3: Delivery riders & cash on delivery

**Riders**
- New staff role **Delivery rider** (owner or manager adds it on Setup → Staff; a rider belongs to one branch).
- A rider signs in on the phone and lands on **My deliveries** (`/app/rider/`):
  - what to deliver, with the customer's phone (tap to call) and address (opens the map);
  - **Picked up**, then **Delivered** or **Could not deliver** (with a reason);
  - the cash they hold.

**Dispatch** (Sales → **Deliveries**, owner / manager / cashier)
- Every delivery order (POS or online site) gets a card in four columns: *waiting for a rider*, *rider assigned*, *on the way*, *delivered (last 12 h)*.
- Each card shows the kitchen state (cooking / food ready) and how much cash to collect.
- Choose the rider on the card. Staff can also mark picked up / delivered for a rider.
- The board updates live (event `delivery.updated`). A rider gets a message when an order is assigned.

**Cash on delivery**
- On **Delivered**, whatever is still due is recorded as a payment of the new kind *Cash on delivery (rider)*, and the order completes.
  - No cashier shift is needed.
  - In the books: debit **1020 Cash with delivery riders**, a new cash-and-bank account added to every chart.
- A prepaid order (online or at the counter) is just closed; nothing is collected.
- The rider hands the cash in at the counter: **Receive cash** on the Deliveries page.
  - It goes into the receiving cashier's open shift: the shift report has a *rider cash* line, and the expected drawer cash includes it.
  - In the books: debit Cash, credit Cash with delivery riders.
  - **Cash handed in** lists the history.
- The online order's tracking page shows **On the way** once the rider picks it up, and **Delivered** at the end.

**Report**: Reports → Sales → **Deliveries & riders**. Per rider: delivered, not delivered, still open, average ride (picked up → delivered), average order-to-door time, cash collected, handed in and held now.

API: `/api/deliveries/` (`?board=1`; actions `assign`, `picked-up`, `delivered`, `failed`, `riders`, `mine`, `settle`, `settlements`). Riders see only their own deliveries.

## Phase TB4: Counter screens

Sales → **Counter screens** (`/app/screens/`) opens three full-screen pages and holds their settings: welcome message, payment QR picture with a line of text, kiosk on / off, and whether the kiosk offers "Eat here".

**Customer display** (`/app/display/`)
- A window on the second screen facing the customer. Open it from the hub, or with the 🖥️ button in the POS, in the **same browser** as the POS. It follows the POS directly in the browser (BroadcastChannel), so there is no delay and no server traffic.
- It shows the items, the bill (VAT, service, discount, paid, to pay) and the payment QR (e.g. your bKash merchant QR).
- After payment it says thank you and shows the change, then returns to the welcome screen.

**Order-ready board** (`/app/ready-board/`)
- A TV at the pickup counter: token numbers (the order number) in **Preparing** and **Ready, please collect**, fed live by the kitchen display. A new ready number pulses and chimes.
- It shows takeaway, kiosk and counter orders from the last 3 hours. Table orders and deliveries are left out.
- Staff tap a ready number twice when it is collected; its kitchen tickets are marked served.
- A ready order leaves the board on its own after 45 minutes.

**Self-order kiosk** (`/app/kiosk/`)
- A tablet signed in with a cashier account. The customer:
  1. chooses Eat here / Take away;
  2. picks items (sizes, extras) and adds an optional name;
  3. gets a big token number and "please pay … at the counter", with the payment QR if one is set.
- The order appears in the POS as an open, unpaid order (source *Self-order kiosk*), with a beep. Paying it sends it to the kitchen, so nothing is cooked unpaid.
- The kiosk has its own English / বাংলা switch for customers; it does not change the staff account's language.
- It goes back to the start after 90 seconds without a touch.
- A ⋯ button lets staff leave the kiosk.

API: `/api/screens/settings/` (GET; PATCH by owner or manager, multipart for the QR picture), `/api/screens/ready-board/` (GET; POST `{order}` = collected), `/api/screens/kiosk/` (GET menu; POST `{eat_in, name, items}`). Live event: `kiosk.order`.

Not done yet: paying online at the kiosk itself (customers pay at the counter or by scanning the payment QR and showing the cashier).

## Phase TB5: Refunds, reasons & menu tools

**Refunds** (Orders → bill → **Refund**, or POS → More → *Refund a payment*; managers and owners)
- Give back part or all of each payment, by method, with a reason. A closed bill's refund is booked as a sales return (sales returns + the VAT share, against each method's account). On a bill that is still open, the refund lowers what was paid, so the order can then be cancelled.
- Cash and cash-on-delivery money goes out of the refunder's open shift and shows on the shift report. Food that was never made can **go back to stock** at its original cost.
- Report: **Reports → Refunds**. Cancelled orders and removed items are in *Discounts, voids & cancellations*.

**POS setup** (`/app/pos-setup/`)
- **Reasons:** fixed lists for cancel / remove kitchen item / refund / discount. Staff pick one or type another.
- **Cash counters:** several tills per branch. With counters, a shift opens on one counter (one open shift per counter) and its report shows that drawer.
- **Kitchen stations:** e.g. kitchen, bar, grill, each with its own network or USB printer and number of copies (printing is in TB6).

**Menu tools** (Menu page)
- **Export ▾** Excel / CSV, and **Import** of the same columns (check first; all or nothing, errors listed by row).
- **Photos:** many photos at once, matched to items by code or name.
- **Dietary & allergen tags** (veg, vegan, halal, spicy, gluten free, nuts, dairy, seafood, egg, new), shown on the QR menu, shop and kiosk.
- **Arrange:** drag categories and items (or use ↑ ↓) to set their order.

**Monthly expenses** (Expenses → *Monthly expenses*): rent, internet and the like are made on their day each month as owed expenses waiting for approval (`manage.py run_recurring_expenses`).

API: `/api/orders/<id>/refund/` (GET what can be refunded; POST `{lines:[{key, amount}], reason, note, restock}`), `/api/reasons/`, `/api/counters/`, `/api/kitchen-stations/`, `/api/recurring-expenses/`, `/api/menu/export/?as=csv`, `/api/menu/import/` (multipart, `dry_run`), `/api/menu/photos/`, `/api/menu/reorder/`.

## Phase TB6: Sign-up, integrations & printing

**Public site and sign-up**
- `/` is the public landing page with plan prices (monthly / yearly / lifetime) and a sign-up form. Sign-up makes the restaurant, its owner, a main branch and a free trial, then opens the **setup wizard** (`/app/welcome/`: restaurant → branch → menu → tables → staff). `SELF_SIGNUP=0` closes it. Spam guard: a hidden field and 5 sign-ups per hour per IP.
- Root chooses which plans are public, and can give a plan a **lifetime** price.

**"I paid by bank / bKash"**: owners send the transaction id (and a receipt photo) for an invoice or a plan period from Settings → Subscription invoices. Root checks it on **Payments to check** and approves (invoice paid, subscription extended) or rejects with a reason.

**Integrations** (`/app/integrations/`, owner)
- **Webhooks:** `order.created`, `order.paid`, `order.ready`, `order.cancelled`, `order.refunded`. Each is a JSON POST signed with `X-RMS-Signature: sha256=HMAC(secret, timestamp + "." + body)` and `X-RMS-Timestamp`. Retries come after 1, 5, 30, 120 and 720 minutes (`manage.py run_integration_jobs`). Private / local addresses are refused unless `WEBHOOK_ALLOW_PRIVATE=1`.
- **SMS & WhatsApp:** SSL Wireless or BulkSMSBD for SMS, and the WhatsApp Cloud API. Keys are stored encrypted. Bill receipts and "order ready" messages are sent automatically; booking reminders and CRM campaigns use the same account.
- **Printing (ESC/POS):** kitchen tickets print on their station's printer, and bills on the `receipt` station. A small agent in the branch, [`tools/print_agent.py`](tools/print_agent.py) (Python 3, no packages), collects the jobs over HTTPS and sends them to network (port 9100) or USB printers:
  `python tools/print_agent.py --server https://your-site --token <TOKEN> [--usb usb1=/dev/usb/lp0]`
- **Data export:** a ZIP of CSV files with all the restaurant's data.

**Root:** *Storage* shows database size, uploaded files and rows per restaurant.

**AI helpers (optional):** `pip install -r requirements-ai.txt` and set `ANTHROPIC_API_KEY`. They write a menu description in English or Bangla (Menu → item → ✨), and a weekly sales summary (Reports → ✨ Weekly summary). Both use Claude (`AI_MODEL`, default `claude-opus-5-5`) and only send the numbers or dish details they need. With no key, the buttons are hidden.

API: `/api/public/plans/`, `/api/public/signup/`, `/api/payment-requests/`, `/api/root/payment-requests/<id>/approve|reject/`, `/api/webhooks/` (+ `test`, `deliveries`, `rotate-secret`), `/api/messaging/`, `/api/print-agents/`, `/api/print-jobs/` (+ `test`, `receipt`, `retry`), `/api/print-agent/jobs/` (agent token), `/api/data-export/`, `/api/root/storage/`, `/api/ai/status|menu-description|weekly-summary/`.

## Phase 9: Security & launch

- **Security:** report filters from the address bar are checked and escaped. Shift colours must be real colours. HR documents and payment receipts must really be PDF / image / Office files (the content is checked). Every API call is rate-limited per user and per IP, on top of the login, sign-up, guest and export limits. Security headers and HTTPS settings for production. The app refuses to start in production with the default secret key.
- **Deploy:** [`deploy/`](deploy/) has the Dockerfile, a docker-compose stack (Nginx with HTTPS, Daphne, PostgreSQL, Redis, a jobs runner) and an `.env` template. See [docs/DEPLOY.md](docs/DEPLOY.md). Health check: `/api/health/`.
- **Encrypted backups:** `BACKUP_PASSPHRASE=... python manage.py backup` (database + uploaded files, encrypted; `--decrypt`, `--list`). It runs nightly in the jobs service.
- **Error reports:** set `SENTRY_DSN` and install `sentry-sdk` (optional).
- **Load test:** [`tools/load_test.py`](tools/load_test.py) (standard library only).
- **User manual:** [docs/USER_MANUAL.md](docs/USER_MANUAL.md).

## Writing a new module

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
