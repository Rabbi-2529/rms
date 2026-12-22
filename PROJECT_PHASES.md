# RMS — Restaurant Management System
## Project Phase Plan

**Stack:** Python · Django · Django REST Framework · PostgreSQL · Redis · Celery · Django Channels · Flutter (Mobile + Desktop) · HTML/CSS/JS web app (served by Django)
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
| TB | TableTrack gap features (QR ordering, delivery, customer screens…) | 33–40 | 8 wks |
| WB | Website & Offers (beautiful restaurant websites, buy-one-get-one and other offers) | 41–47 | 6.5 wks |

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

**Django apps:** `inventory`, `purchases` (suppliers live in `purchases`)

| Feature | Details |
|---|---|
| Items & units | Raw materials, units + unit conversion (kg ↔ g, litre ↔ ml) |
| Recipes (BOM) | Link each menu item to ingredients & quantities; default ingredients per menu category pre-fill new dishes |
| Auto-deduction | Stock reduces automatically on every sale (via order signals) |
| Suppliers | Supplier list, contact, payable balance |
| Purchase | Purchase requisition → Purchase Order → GRN (goods received) → Purchase return |
| Stock movements | Stock in/out ledger, adjustment, wastage/spoilage with reason |
| Stock transfer | Branch → Branch (any plan with 2+ branches; a central store is just another branch) |
| Alerts | Low stock, expiry date alerts |
| Valuation | Weighted average cost per branch, food cost % per item and size |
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

**Django apps:** `crm` (loyalty lives in the same app: points need the customer, and one app keeps them in one transaction)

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

Code lives in `clients/` (Flutter 3.50, no third-party packages beyond Flutter's own Material library).

**POS Desktop (clients/pos_desktop) — first version done.** Password or PIN sign-in. Dine-in / takeaway / delivery orders, sizes and extras, sending to the kitchen, payment by the restaurant's own methods, shifts, and bills printed on the PC's printer. Offline orders are kept on the PC and sent later; the server's new `client_ref` on `POST /api/orders/` stops duplicates. Not yet in the app (still on the web POS): discounts, coupons, points, split / merge / move, voids, refunds, and QR / website order queues.

**Kitchen Display (clients/kitchen_display) — first version done.** Windows and Android tablet. New / Preparing / Ready columns with live updates over the branch websocket, sound and glow for new tickets, ages that turn amber and red, a station filter, dish totals for batch cooking, a 3-second Undo on each move, ticket printing on Windows, and the screen kept awake. The Windows build is tested against a server. The Android tablet build (`app-release.apk`, signed with the development key) is built and checked, but not yet run on a tablet.

**Shared code (clients/rms_shared):** sign-in screen, server connection, live connection, storage, printing and the look, used by every app.

| App | Platform | Users | Key features | Ready by |
|---|---|---|---|---|
| **POS Desktop** ✅ first version | Windows | Cashier | Billing, tables, KOT print, **offline mode** (saved on the PC + sync) | Week 12 |
| **Kitchen Display** ✅ first version | Android tablet / Desktop | Chef | Live orders, status update | Week 12 |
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
- Added: purchases (summary, by supplier, by item & price, purchase orders, returns, supplier dues with ageing),
  bills register, order types & tables, discounts / voids / cancellations, VAT & service charge, customer dues,
  wastage, reorder list & expiry, customers & visits, ratings, coupons & loyalty points, leave — 29 reports in a
  Reports menu, each on its own page

---

## Phase 9 — QA, Security & Launch (Week 30–32) ✅ done except UAT, video tutorials and store submission (these need people and the Flutter apps)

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

## Phase TB — TableTrack gap features (Week 33–40)

Compared with TableTrack, a restaurant SaaS sold on CodeCanyon, using its public pages (landing page, CodeCanyon item and add-ons, help-article titles); the demo was not signed into.
RMS is already ahead on accounts, HRM & payroll, purchasing, CRM campaigns, 29 reports, Bangla and Bangladeshi payments.
The gaps are mostly **guest-facing ordering** and **front-of-house screens**. Ordered by value for restaurants in Bangladesh:

**TB1 — QR table ordering & waiter call (2 wks)** ✅ done
- A QR code for every table (printable sheet). Guests scan it, see the menu (photos, Bangla/English) and place an order that arrives at the POS as a new order for that table.
- Settings choose whether guest orders go to the kitchen straight away or wait for staff to accept them.
- "Call waiter" and "Ask for bill" buttons send a live alert to the POS and the waiter (a "waiter request").
- Guests can follow the order status (received → cooking → served) and rate the meal (the CRM feedback link already exists).

**TB2 — Online ordering site per restaurant (2 wks)** ✅ done (logo on receipts and custom domains left for later)
- A branded order page (logo, colours, cover photo, open hours) at `/r/<restaurant>/` for takeaway and delivery, with a choice of branch.
- Guests pay online (SSLCommerz: bKash / Nagad / cards, reusing this phase's gateway code) or pay cash on delivery.
- Opening hours and holidays per branch; ordering is closed outside them. Minimum order and delivery fee per zone.
- Theme and brand settings: logo on receipts, the web app and the order site.
- Later: own subdomain or custom domain per restaurant.

**TB3 — Delivery management (1.5 wks)** ✅ done (rider page on the phone included)
- Delivery riders (staff role "rider"), assigning orders, and statuses: assigned → picked up → delivered.
- Delivery zones and fees.
- **COD cash tracking:** cash each rider has collected and handed in, with postings to the books.
- Delivery report: per rider, times and COD due.
- Later: rider page on the phone, then the Flutter rider app (Phase 7).

**TB4 — Front-of-house screens (1 wk)** ✅ done (online payment at the kiosk left for later; customers pay at the counter or by the payment QR)
- **Customer display:** a second screen at the counter showing the items and total live as the cashier rings them up, plus a bKash / payment QR.
- **Order-ready board:** token numbers moving from "Preparing" to "Ready" for takeaway pickup, fed from the kitchen display.
- **Kiosk:** self-order on a tablet in the shop (the QR menu in full-screen mode), paid at the counter or online.

**TB5 — Refunds, reasons & menu tools (1 wk)** ✅ done
- Refund a paid bill, in part or in full, with a reason. It reverses the payment by method and in the books, and returns stock if chosen. Today a paid order cannot be cancelled.
- Fixed lists of cancel and refund reasons. Refund, cancelled-order and removed-KOT-item reports.
- Menu import and export (Excel / CSV), item photos in bulk, allergen and dietary tags (veg, halal, spicy), sorting categories and items by dragging.
- Recurring expenses (rent, internet each month).
- Several POS counters per branch, each with its own cash drawer, and several kitchens per branch with their own KOT printers.

**TB6 — SaaS growth & integrations (1.5 wks)** ✅ done (AI helpers need an Anthropic API key; printing needs the print agent in the branch)
- Public landing page with plan prices, **self sign-up with a free trial**, and an onboarding wizard (restaurant → branch → menu → tables → staff). Today only Root creates restaurants.
- Lifetime plans. "I paid by bank / bKash" requests that owners send with a reference, and Root approves.
- Outgoing **webhooks** (order created / paid / ready), **WhatsApp** messages (receipt, order ready, booking reminder), and an SMS provider for Bangladesh (e.g. SSL Wireless / BulkSMSBD).
- Direct printing to network and USB thermal printers (ESC/POS) through a small print agent, with KOT printing per kitchen station.
- Restaurant data export and backups for owners, plus a Root storage dashboard.
- Optional AI helpers: write menu descriptions in Bangla and English, and a weekly sales summary.

Not planned: TableTrack's "Hotel" module (room service). Add it later if hotel restaurants ask for it.

**Deliverables:** guests can order and pay from a table QR code or the restaurant's own site; riders and COD are tracked; counter and pickup screens; refunds; self sign-up.

---

## Phase WB — Website & Offers (Week 41–47)

Restaurants already have a basic website (WB0 below). This phase makes the websites look premium and lets restaurants run real offers, such as buy one get one, everywhere they sell.

**WB0 — Website foundation** ✅ done
- One website per restaurant, turned on by Root: home, menu (live from the panel), about us, gallery, contact form, table booking, extra pages, Bangla / English.
- Free address `<restaurant>.<platform domain>`, plus an own domain that Root connects. Root also chooses each website's theme, colours and letters.
- 6 themes in 5 layouts; Root manages the theme library.

**WB1 — Offers engine (1.5 wks)** ✅ done
- New offer types on top of today's coupons (percent / amount off):
  - **Buy X get Y free:** buy 1 get 1, buy 2 get 1, or buy a pizza and get a drink free. The free item can be the same item or a different item or category.
  - **Combo / meal deal:** fixed price for a set, e.g. burger + fries + drink for 350.
  - **Item or category discount:** e.g. 20% off all pizzas, or 50 off one item.
  - **Free item or free delivery** above a minimum bill.
- Each offer has:
  - a schedule: dates, weekdays and happy-hour times
  - which branches it runs in
  - where it applies: POS, QR table order, kiosk, online order site
  - limits: total uses, uses per customer, new customers only
  - a picture and a short text
- Offers apply automatically at the POS, the QR menu, the kiosk and the online order site. The bill, receipt and KOT show "Offer: Buy 1 get 1 — Burger" lines.
- The best offer is chosen when several fit. Staff can remove one with a reason.
- Discounts post to the books as today, and an offer usage report shows times used, discount given and sales brought in.

**WB2 — Offers on the website and order site (1 wk)** ✅ done. Guests also order inside the website itself (/order/), not on a separate page; paying online brings them back to the website.
- An **Offers page** and an offer banner slider on the home page, with "Offer" ribbons on menu items and countdowns for offers that end soon.
- An "Order now" button that opens the order site with the offer already in the basket.
- An optional popup for the main offer, shown once per visitor.
- A coupon code box on the order site.

**WB3 — Premium website design (2 wks)** ✅ done. The 4 new themes are Luxe, Fresh, Urban (named so because "Street" was already a theme) and Family. The home page has 13 sections; the owner switches them on or off and orders them by dragging or with ↑ ↓.
- New full designs instead of the simple one:
  - a full-width hero slider with several photos (or a short video) and a sticky header with the "Order online" button
  - a menu with category tabs, search, item photos and an item pop-up, plus a popular dishes carousel
  - customer reviews taken from real ratings, team / chef section, numbers (years, dishes, happy guests)
  - a photo gallery with a lightbox, an "Open now / Closed" badge, a map, and floating WhatsApp and call buttons
  - a bottom bar on phones, and gentle scroll animations
- 4 new themes, such as Luxe (dark, fine dining), Fresh (café), Street (bold fast food) and Family (classic Bangladeshi).
- **Section builder:** the owner turns home-page sections on or off and drags them into order.
- Pictures are resized and served as WebP and loaded lazily, so pages stay fast on mobile data.

**WB4 — Content, SEO and marketing (1 wk)** ✅ done. Website → "Look & language" turns on both languages; every owner text (site, pages, slides, team, news) gets a second-language box, and visitors switch with a link (remembered). Google Analytics and Pixel run only on the published site, never in the owner's preview.
- News / blog posts and events (e.g. live music on Friday, iftar buffet).
- Separate Bangla and English text for each field the owner writes.
- Better search and sharing:
  - menu and offer details in Google's format (schema)
  - share pictures for Facebook
  - fields for the Google Analytics id and the Facebook Pixel id
- Newsletter / "Get offers by SMS" sign-up that adds the guest to CRM customers for campaigns.

**WB5 — Order and account on the website (1 wk)** ✅ done. Guests sign in at "My account" with their phone number and a 6-digit SMS code (no password; codes last 10 minutes, 5 wrong tries, 3 codes per number in 15 minutes; codes and sign-ins are stored only as hashes). Sign-in shows only when Customers (CRM) is on and an SMS account is set up; while developing, the page shows the code. The owner can turn accounts off under Website → Contact & marketing, and can take any rating off the website under CRM → Feedback. The website pages were also tidied: less empty space, line icons in place of emoji, a printed-menu style menu page, a photo-grid gallery, a new footer, and the order screen in the website's own colours.
- Ordering inside the website in the same theme, with no jump to a plain page.
- Guest accounts by phone number with a one-time code: order history, one-tap reorder, loyalty points and personal coupons.
- Guests rate their order, and good reviews can be shown on the website.

**Deliverables:** every restaurant has a modern website with its own look, runs buy-one-get-one, combo and happy-hour offers that work the same on the POS, QR, kiosk, order site and website, and can measure what each offer earns.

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
│       ├── menu/              # ✅
│       ├── tables/            # ✅
│       ├── orders/            # ✅ OMS: orders, KOT + websocket, payments, printing
│       ├── shifts/            # ✅ cash register
│       ├── inventory/
│       ├── purchases/
│       ├── suppliers/
│       ├── accounts/
│       ├── expenses/
│       ├── hrm/
│       ├── payroll/
│       ├── crm/
│       ├── loyalty/
│       └── reports/           # ✅ 29 reports, dashboard, Excel export, email schedules
├── apps_flutter/              # POS desktop, waiter, owner, staff apps
└── (web app lives in backend/apps/web)  # ✅ plain HTML/CSS/JS pages
```

## Progress

| Phase | Status |
|---|---|
| 1. Core Platform | ✅ Backend API done (auth, roles, restaurants, branches with plan limits, plans, subscriptions, invoices, audit log, 44 tests). ✅ Web screens done: sign in, Root restaurants/plans/invoices, dashboard, branches, staff, settings. |
| 2. OMS / POS | ✅ Backend API done (menu, tables, orders, KOT + live kitchen websocket, discounts, VAT, service charge, split/merge/transfer, payments, shifts with X/Z reports, receipt/KOT print text, online-order API, 71 tests in total). ✅ Web screens done: POS, kitchen display (live), menu, tables, orders, shifts. Flutter desktop POS and kitchen display apps still to build. |
| 3. Inventory | ✅ Backend API done (units with conversion, stock items, recipes per size and add-on, automatic deduction on sale, suppliers with balance and statement, purchase order → approve → goods received (partial) → returns, supplier payments, weighted average cost, adjustments and wastage, branch transfers, blind stock counts with variance, low-stock and expiry alerts, food cost %, default ingredients per menu category, 90 tests in total). ✅ Web screens done: stock, purchases, suppliers, items & recipes, transfers & counts; searchable dropdowns (Select2), sortable tables (DataTables) and calendar date pickers (flatpickr) across the web app. |
| 4. Accounts | ✅ Backend API done (default chart of accounts, double-entry journal with journal / payment / receipt / contra vouchers and reversals, automatic postings from sales, cost of food, purchases, returns, supplier payments, stock changes, shift cash differences and expenses, expenses with approval and pay-later, customer dues collection, bank reconciliation, VAT report, trial balance, P&L (by branch), balance sheet, cash flow, ledgers, receivable / payable aging, lock date and year-end closing, 102 tests in total). ✅ Web screens done: accounts overview, expenses, journal & vouchers, cash & bank, financial reports, chart of accounts. Payroll postings come with Phase 5. |
| 5. HRM & Payroll | ✅ Backend API done (employees with documents, departments, designations, shift patterns and weekly roster, holidays, attendance from app GPS / QR check-in, biometric device import or HR entry with late / early / overtime rules, leave types with yearly limits, apply / approve and balances, salary structures with allowances and fixed deductions, advances and loans, monthly payroll runs from attendance with draft adjustments and recalculation, payslips, bank sheet, postings to Accounts per branch, 113 tests in total). ✅ Web screens done: employees, attendance, shift roster, leave, HR setup, payroll, and "My HR" self-service for every staff member; sidebar modules now open and close as sub-menus. |
| 6. CRM & Loyalty | ✅ Backend API done (customers by phone with order history, favourite items and total spend; points earned on paid bills and used on the next one, with tiers that earn faster; coupons with codes and limits, code-less offers for happy hour / weekdays / combos, personal birthday coupons; rating link on the receipt with a public rating page; SMS / email campaigns to customer groups, now or scheduled; table bookings with double-booking check and SMS reminders; `run_crm_jobs` for scheduled work; 124 tests in total). ✅ Web screens done: customers overview, customers, reservations, coupons & offers, campaigns, feedback, loyalty setup, and the customer / points / coupon panel in the POS. Exit criterion met: a customer earns points at the POS and uses them on the next order (tested end to end, books balance). |
| 8. Reports & Dashboards | ✅ Backend API done (29 reports from one registry — sales, purchases, inventory, finance, customers, HR — each filtered by plan, role and branch; Excel download without extra packages; email schedules daily / weekly / monthly with Excel attached via `send_report_emails`; owner dashboard with today against last week, hourly and 14-day charts, top items, payments, branches and alerts). ✅ Web screens done: new dashboard, Reports menu with every report on its own page (period, branch, charts with a table view, Excel, print / PDF), report index, email schedules. Done before Phase 7 because Flutter is not installed yet. |
| Languages | ✅ Bangla and English across the web app: switch in the top bar and on the sign-in page, saved per person; Bangla Excel files and report emails; about 1,850 texts and 270 patterns in `bn.json`. |
| Payments | ✅ Each restaurant has its own payment methods (Cash, Card, bKash, Nagad, Rocket, Bank transfer, plus any it adds), each linked to an account in the books and optionally requiring a transaction id. They are used at the POS and appear on receipts, shift reports and sales reports. Owners pay plan invoices online through SSLCommerz (bKash, Nagad, Rocket, cards, net banking), confirmed with the gateway's server before the plan renews; a test gateway is used in development. |
| TB. TableTrack gap features | ✅ **TB1 done:** table QR codes (printable, in English and Bangla), a guest phone page with menu, basket, live order status, call waiter and ask for the bill; POS alerts with accept / reject; settings for ordering mode and auto-send. ✅ **TB2 done:** online order site per restaurant at `/r/<slug>/` (takeaway / delivery, delivery areas and fees, opening hours, holidays, pause, cash on delivery or SSLCommerz into the restaurant's own account, live tracking, brand settings). ✅ **TB3 done:** delivery rider role, dispatch board, rider phone page, cash on delivery held by riders and handed in to the cashier's shift (with postings), deliveries & riders report. ✅ **TB4 done:** customer display fed by the POS, order-ready board, self-order kiosk paid at the counter. ✅ **TB5 done:** refunds by payment method (books, shift cash, optional restock), reason lists, refunds report, menu Excel / CSV import and export, bulk photos, dietary tags, drag-to-arrange, monthly expenses, several cash counters and kitchen stations per branch. ✅ **TB6 done:** public landing page with prices, self sign-up with a trial and a setup wizard, lifetime plans, "I paid by bank / bKash" with Root approval, signed webhooks with retries, SMS (SSL Wireless / BulkSMSBD) and WhatsApp messages, ESC/POS printing through a print agent, owner data export, Root storage page, optional Claude AI helpers. |
| WB. Website & Offers | ✅ **WB0 done:** website per restaurant (turned on by Root), free subdomain and own domain connected by Root, Root-chosen themes, contact messages and table bookings. ✅ **WB1 done:** offers engine (buy X get Y, combos, item/category and bill offers, happy hours, limits), applied by itself on the POS, QR, kiosk and order site; staff can take an offer off with a reason; "Offers used" report. ✅ **WB2 done:** offers page, home banner slider, pop-up, ribbons, countdowns, coupon box, "Order with this offer", and ordering inside the website. ✅ **WB3 done:** hero photo slider or video, sticky header, menu tabs, search and dish pop-up, popular dishes from real sales, real reviews, team, numbers, gallery lightbox, open/closed badge, WhatsApp/call buttons, phone bottom bar, scroll animations, WebP pictures, 4 new themes (Luxe, Fresh, Urban, Family) and the home section builder. ✅ **WB4 done:** news and events, Bangla and English for every owner text, menu/offer/event schema, share pictures, Google Analytics and Facebook Pixel ids, "Get offers by SMS" sign-up into Customers. ✅ **WB5 done:** guest accounts by SMS code with order history, one-tap reorder, points, personal coupons and order ratings; good reviews on the website (owner can hide any); cleaner, emoji-free website pages. Root panel also gained subscriptions, platform settings, software logo and plan cards, and a "Logo colour" panel colour taken from the uploaded logo. The order page has the basket beside the menu and a two-part checkout; the public main page was redesigned. |
| 9. QA, Security & Launch | ✅ Escaped report filters and shift colours, upload content checks, per-user / per-IP rate limits, security headers and HTTPS settings, production secret-key guard, encrypted backups (`manage.py backup`), Docker + Nginx + PostgreSQL + Redis deploy files with a jobs runner, health check, optional Sentry, load-test script, user manual and deploy guide. Not done: UAT with pilot restaurants, video tutorials, app store submission (after Phase 7). Coverage needs `coverage` (not installed). |

## Team

| Role | Count |
|---|---|
| Project Manager | 1 |
| Django Backend Developer | 2 |
| Flutter Developer (Mobile + Desktop) | 2 |
| Web Developer (HTML/CSS/JS) | 1 |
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
