"""Web application pages (HTML + CSS + plain JavaScript, no build step).

Each page is a light HTML shell; its script loads data from the REST API with the
JWT kept in the browser, so the web app and the mobile/desktop apps use the same API.
"""
from django.urls import path
from django.views.generic import TemplateView

# url, page id, title, script, layout
PAGES = [
    ("", "dashboard", "Dashboard", "admin.js", ""),
    ("root/", "root-dashboard", "Platform dashboard", "root.js", ""),
    ("root/restaurants/", "root-restaurants", "Restaurants", "root.js", ""),
    ("root/plans/", "root-plans", "Plans", "root.js", ""),
    ("root/invoices/", "root-invoices", "Invoices", "root.js", ""),
    ("root/payments/", "root-payments", "Payments to check", "root.js", ""),
    ("root/storage/", "root-storage", "Storage", "root.js", ""),
    ("root/subscriptions/", "root-subscriptions", "Subscriptions", "root.js", ""),
    ("root/settings/", "root-settings", "Platform settings", "root.js", ""),
    ("root/websites/", "root-websites", "Restaurant websites", "site-admin.js", ""),
    ("root/website-themes/", "root-website-themes", "Website themes", "site-admin.js", ""),
    ("integrations/", "integrations", "Integrations", "integrations.js", ""),
    ("welcome/", "welcome", "Set up your restaurant", "welcome.js", ""),
    ("branches/", "branches", "Branches", "admin.js", ""),
    ("staff/", "staff", "Staff", "admin.js", ""),
    ("settings/", "settings", "Settings", "admin.js", ""),
    ("menu/", "menu", "Menu", "menu.js", ""),
    ("tables/", "tables", "Tables", "tables.js", ""),
    ("pos/", "pos", "POS", "pos.js", "wide"),
    ("kitchen/", "kitchen", "Kitchen display", "kitchen.js", "wide"),
    ("orders/", "orders", "Orders", "orders.js", ""),
    ("waiter-requests/", "waiter-requests", "Waiter requests", "waiter.js", ""),
    ("payments/", "payments", "Payments", "payments.js", ""),
    ("payments/due/", "payments-due", "Due payments", "payments.js", ""),
    ("website/", "website", "Website", "website.js", ""),
    ("shifts/", "shifts", "Shifts", "orders.js", ""),
    ("online-store/", "online-store", "Online store", "onlinestore.js", ""),
    ("deliveries/", "deliveries", "Deliveries", "delivery.js", "wide"),
    ("rider/", "rider", "My deliveries", "delivery.js", ""),
    ("screens/", "screens", "Counter screens", "screens.js", ""),
    ("pos-setup/", "pos-setup", "POS setup", "possetup.js", ""),
    ("display/", "display", "Customer display", "screens.js", "screen"),
    ("ready-board/", "ready-board", "Order-ready board", "screens.js", "screen"),
    ("kiosk/", "kiosk", "Self-order kiosk", "kiosk.js", "screen"),
    ("stock/", "stock", "Stock", "inventory.js", ""),
    ("stock/items/", "stock-items", "Stock items & recipes", "inventory.js", ""),
    ("stock/transfers/", "stock-ops", "Transfers & counts", "inventory.js", ""),
    ("purchases/", "purchases", "Purchases", "purchases.js", ""),
    ("suppliers/", "suppliers", "Suppliers", "purchases.js", ""),
    ("accounts/", "accounts", "Accounts", "accounts.js", ""),
    ("accounts/journal/", "accounts-journal", "Journal & vouchers", "accounts.js", ""),
    ("accounts/bank/", "accounts-bank", "Cash & bank", "accounts.js", ""),
    ("accounts/reports/", "accounts-reports", "Financial reports", "accounts.js", ""),
    ("accounts/chart/", "accounts-chart", "Chart of accounts", "accounts.js", ""),
    ("expenses/", "expenses", "Expenses", "accounts.js", ""),
    ("hr/", "hr", "Employees", "hr.js", ""),
    ("hr/attendance/", "hr-attendance", "Attendance", "hr.js", ""),
    ("hr/roster/", "hr-roster", "Shift roster", "hr.js", ""),
    ("hr/leave/", "hr-leave", "Leave", "hr.js", ""),
    ("hr/setup/", "hr-setup", "HR setup", "hr.js", ""),
    ("payroll/", "payroll", "Payroll", "hr.js", ""),
    ("me/", "me", "My HR", "hr.js", ""),
    ("crm/", "crm", "Customers & loyalty", "crm.js", ""),
    ("crm/customers/", "crm-customers", "Customers", "crm.js", ""),
    ("crm/reservations/", "crm-reservations", "Reservations", "crm.js", ""),
    ("crm/coupons/", "crm-coupons", "Coupons & offers", "crm.js", ""),
    ("offers/", "offers", "Offers", "offers.js", ""),
    ("crm/campaigns/", "crm-campaigns", "Campaigns", "crm.js", ""),
    ("crm/feedback/", "crm-feedback", "Feedback", "crm.js", ""),
    ("crm/loyalty/", "crm-loyalty", "Loyalty setup", "crm.js", ""),
    ("reports/", "reports", "Reports", "reports.js", ""),
    ("reports/schedules/", "reports-schedules", "Report emails", "reports.js", ""),
    ("reports/<slug:key>/", "report", "Report", "reports.js", ""),
]

app_name = "web"

urlpatterns = [
    path("login/", TemplateView.as_view(template_name="web/login.html",
                                        extra_context={"page": "login", "title": "Sign in", "script": "login.js"}),
         name="login"),
    # Guests at a table: menu, order, call a waiter (QR code on the table). No sign-in.
    path("t/<str:token>/", TemplateView.as_view(template_name="web/guest.html",
                                                extra_context={"page": "guest", "title": "Menu", "script": "guest.js"}),
         name="guest-table"),
    # The guest's rating page (link on the receipt): no sign-in.
    path("feedback/<str:token>/", TemplateView.as_view(template_name="web/feedback.html",
                                                       extra_context={"page": "feedback", "title": "Rate your meal",
                                                                      "script": "feedback.js"}),
         name="feedback"),
] + [
    path(url, TemplateView.as_view(template_name="web/page.html",
                                   extra_context={"page": page, "title": title, "script": script, "layout": layout}),
         name=page)
    for url, page, title, script, layout in PAGES
]
