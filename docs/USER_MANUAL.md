# RMS user manual

RMS runs a restaurant, or a chain of restaurants, from a web browser: the POS, the kitchen, stock, accounts, staff and customers. Every screen works in **English and Bangla**. Use the 🌐 switch in the top bar; each person's choice is saved.

This manual follows a normal day. Each section says who does the job.

---

## 1. Getting started

### 1.1 Sign up (restaurant owner)
1. Open the RMS home page and press **Start your free trial**.
2. Enter the restaurant name, your name, mobile, email, a username and a password (8+ characters, not only numbers). Then choose a plan.
3. Press **Create my restaurant**. You are signed in, and the **setup wizard** opens.

### 1.2 The setup wizard (owner)
The wizard has five steps. Each one can be skipped and done later.

| Step | What you do | Where to change it later |
|---|---|---|
| Restaurant | Name, phone, currency, VAT/BIN number, time zone, address | Settings → Restaurant |
| Branch | Name, phone and address of your first branch | Branches |
| Menu | A few items with a category and price | Menu |
| Tables | How many tables, seats each, name prefix (T1, T2…) | Tables |
| Staff | A sign-in for each person, with their role | Staff |

### 1.3 Roles
| Role | Can use |
|---|---|
| Owner | Everything, including billing, integrations and data export |
| Manager | Their branch: POS, refunds, menu, stock, staff rosters, reports |
| Cashier | POS, payments, their own shift |
| Waiter | Taking orders, tables, guest calls |
| Chef | Kitchen display |
| Storekeeper | Stock, purchases, transfers, counts |
| Accountant | Accounts, expenses, financial reports |
| HR | Employees, attendance, leave, payroll |
| Rider | Their deliveries on the phone |

Staff can sign in with a password, or with a **POS PIN** (Settings → My account → Set my POS PIN).

---

## 2. Before the first sale

### 2.1 Menu (owner, manager)
- **Menu → + Item:** name, category, price, sizes (Small / Large), add-ons, VAT %, kitchen station, photo and **dietary tags** (veg, halal, spicy…). Guests see the tags on the QR menu, the online shop and the kiosk.
- **Import:** *Export ▾ → Excel* gives a file with your current menu. Edit it in Excel, then use **Import → Check file**. Mistakes are listed by row and nothing is saved until the file is clean. Then press **Import**.
- **Photos:** upload many photos at once. Name each one after the item's code or name, e.g. `B12.jpg` or `chicken-biryani.png`.
- **Arrange:** drag categories and items into the order guests and staff should see.
- **✨ Write in English / Bangla** (only if the AI helper is switched on): drafts a description for you to check and edit.

### 2.2 POS setup (owner, manager): *POS setup* in the sidebar
- **Reasons:** the lists staff pick from when they cancel an order, remove a kitchen item, refund or give a discount.
- **Cash counters:** add one per till ("Till 1", "Front counter"). With counters, each cashier opens a shift on a counter and counts that drawer.
- **Kitchen stations:** e.g. `kitchen`, `bar`, `grill`, each with its own printer. A menu item's kitchen station decides which station gets its tickets. The station with code `receipt` prints bills.

### 2.3 Payment methods (owner): *Settings → Payment methods*
Cash, card, bKash, Nagad, Rocket and bank transfer are ready to use. Each method is linked to an account in the books. Methods can require a transaction id.

---

## 3. The working day

### 3.1 Open a shift (cashier)
POS → **Open shift**. Choose your counter (if the branch has counters) and count the opening cash.

### 3.2 Take an order (cashier, waiter)
1. Choose **Dine-in** (and a table), **Takeaway** or **Delivery**.
2. Tap items to add them. Use **+/−** for quantity. Add notes or add-ons.
3. **Send to kitchen** prints a KOT on each station's printer and shows it on the kitchen display.
4. **Pay:** pick a method (or split across several), enter the amount and give the change shown.

Other buttons: discount (cashiers have a limit; more needs a manager), split or merge bills, move a table, void an item (with a reason), and cancel (with a reason).

### 3.3 Kitchen (chef)
The kitchen display shows new tickets live. Tap **Start**, then **Ready**. When every ticket of an order is ready:
- the order-ready board shows the token number;
- takeaway and delivery guests get an "order ready" SMS or WhatsApp message, if it is switched on.

### 3.4 Guests ordering by themselves
- **QR at the table:** Tables → print the QR sheet. Guests scan it, order, call a waiter or ask for the bill. The order arrives at the POS.
- **Online shop:** `your-site/r/<restaurant>/` takes takeaway and delivery orders, paid online or cash on delivery. Set it up under *Online store*.
- **Kiosk and customer display:** *Counter screens*.

### 3.5 Refunds (manager, owner)
Orders → open the bill → **Refund** (or POS → More → *Refund a payment*).
1. Enter how much to give back on each payment (or press **Give back everything**).
2. Choose a reason.
3. If the food was never made or served, tick **Put back in stock**.

A refund on a closed bill is booked as a sales return. Cash goes out of the refunder's open shift. Refunds appear on the shift report and in **Reports → Refunds**.

### 3.6 Close the shift (cashier)
POS → **Close shift**. Count the cash. The X/Z report shows sales, payments by method, refunds and the difference between counted and expected cash.

---

## 4. Stock and purchases (storekeeper, manager)
- **Stock items & recipes:** link each menu item (each size) to its ingredients. Every sale then takes them out of stock.
- **Purchases:** purchase order → approve → goods received (part deliveries allowed) → supplier payment.
- **Transfers & counts:** move stock between branches, and run blind stock counts. Differences are posted as adjustments.
- Low-stock and expiry alerts are on the dashboard and in **Reports → Reorder list & expiry**.

## 5. Accounts (accountant, owner)
Sales, cost of food, purchases, payments, payroll and refunds post to the books by themselves.
- **Expenses:** add a bill now or pay it later. **Monthly expenses** creates rent, internet and similar bills on their day each month, waiting for approval.
- **Journal & vouchers**, **Cash & bank** (with reconciliation), **Financial reports** (trial balance, P&L, balance sheet, cash flow, VAT).
- **Lock date:** after a period is checked, lock it so nobody can change it.

## 6. Staff (HR, manager)
Employees and documents, shift roster, attendance (phone GPS / QR check-in, a fingerprint device file, or by hand), leave, and payroll from attendance with payslips and a bank sheet. Every staff member has **My HR** for their own attendance, leave and payslips.

## 7. Customers (manager, owner)
Customers are found by phone number. Points are earned on paid bills and used on the next one. Coupons and offers, table bookings with SMS reminders, SMS/WhatsApp campaigns, and guest ratings from the link on the receipt.

## 8. Reports (owner, manager, accountant, HR)
*Reports* lists 30+ reports by group (Sales, Purchases, Inventory, Finance, Customers, HR). Pick the period and branch, then download **Excel** or **Print / PDF**. **Email schedules** send a report every day, week or month. The **✨ Weekly summary** (AI helper) writes a short summary of the last 7 days.

---

## 9. Integrations (owner): *Integrations* in the sidebar
- **Webhooks:** your other systems get a signed message when an order is created, paid, ready, cancelled or refunded. Use **Test** to check one, and **Log** to see each attempt. Failed messages are retried for about 15 hours.
- **SMS & WhatsApp:** choose SSL Wireless or BulkSMSBD for SMS, and/or the WhatsApp Cloud API. Keys are stored encrypted. Choose the automatic messages (receipt, order ready). **Send a test** checks the setup.
- **Printers:**
  1. Press **+ Agent** and copy the token (it is shown once).
  2. On a computer in the branch, with Python 3, run
     `python print_agent.py --server https://your-site --token <TOKEN>`.
     Add `--usb usb1=/dev/usb/lp0` (Linux) or `--usb usb1=\\.\USB001` (Windows) for USB printers.
  3. Network printers need their IP address on the kitchen station (port 9100).

  The print queue shows each job. **Print again** resends one.
- **Data export:** a ZIP with every list as CSV, for your own backup.

## 10. Billing (owner): *Settings → Subscription invoices*
- **Pay online** with bKash, Nagad, Rocket or card (when online payment is on).
- Or pay by bank / bKash / Nagad, then press **I paid**. Enter the transaction id and attach the receipt if you have it. The platform team checks it, and the invoice is marked paid. **I paid for a plan…** renews, upgrades or buys a lifetime plan.

## 11. Platform team (Root)
- **Restaurants, Plans, Invoices:** create restaurants, set branch limits, edit plan prices (monthly, yearly, lifetime), and choose which plans the public price page shows.
- **Payments to check:** find the owner's transaction id in the statement, then **Approve** (marks the invoice paid and extends the plan) or **Reject** with a reason the owner sees.
- **Storage:** database size, uploaded files and row counts per restaurant.

---

## Help with common problems
| Problem | What to do |
|---|---|
| "Open a shift first" when taking cash | POS → Open shift (on your counter). |
| Every counter already has an open shift | The cashier on that counter closes their shift first, or a manager adds a counter. |
| Kitchen tickets do not print | Integrations → Printers: is the agent "last seen" recently? Is the station's printer IP right? Use **Test print**. |
| Guests get no SMS | Integrations → SMS & WhatsApp → **Send a test** shows the provider's error. |
| A report is missing | Reports depend on your role and plan. Ask the owner. |
| Forgot password | Sign-in page → *Forgot password*, or the owner/manager resets it under Staff. |
