"""
RMS URL map

/api/auth/...   login, PIN login, refresh, logout, me, passwords
/api/root/...   platform Root admin: restaurants, plans, invoices, stats, audit logs
/api/...        restaurant side: my restaurant, branches, users, roles, plans, invoices, audit logs,
                menu, tables, shifts, orders, kots, pos-settings, integration-keys
/api/integrations/...  X-API-Key: website / delivery platform orders
ws/branch/<id>/?token=  live kitchen / POS events (see config/asgi.py)
/api/docs/      Swagger UI
"""
from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView, TemplateView
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from apps.accounts import views as acc
from apps.core.views import (
    AuditLogViewSet,
    PlatformInfoView,
    RootAuditLogViewSet,
    RootPlatformLogoView,
    RootPlatformSettingsView,
    health,
)
from apps.crm import views as crm
from apps.offers import views as offers
from apps.reports import views as rep
from apps.expenses.views import ExpenseViewSet
from apps.hrm import views as hrm
from apps.inventory import views as inv
from apps.purchases import views as pur
from apps.menu.views import (
    BranchMenuItemViewSet,
    MenuCategoryViewSet,
    MenuItemViewSet,
    ModifierGroupViewSet,
    PosMenuView,
)
from apps.orders.integrations import IntegrationMenuView, IntegrationOrderStatusView, IntegrationOrderView
from apps.payroll import views as pay
from apps.orders.views import IntegrationKeyViewSet, KotViewSet, OrderViewSet, PaymentMethodViewSet, PosSettingsView
from apps.shifts.views import ShiftViewSet
from apps.tables.views import FloorAreaViewSet, TableViewSet
from apps.guest import views as guest
from apps.store import views as store
from apps.website import views as site
from apps.delivery.views import DeliveryViewSet
from apps.orders import screens
from apps.orders import setup_views as setup
from apps.orders.payment_views import OrderPaymentViewSet
from apps.integrations import ai
from apps.integrations import views as integ
from apps.subscriptions import signup
from apps.menu import tools as menu_tools
from apps.subscriptions.views import (
    InvoiceViewSet,
    PaymentIpnView,
    PaymentReturnView,
    PlanViewSet,
    RootInvoiceViewSet,
    RootPlanViewSet,
    RootSubscriptionViewSet,
    TestCheckoutView,
)
from apps.tenants.views import BranchViewSet, MyRestaurantView, RootRestaurantViewSet, RootStatsView
from apps.users import views as user_views

root_router = DefaultRouter()
root_router.register("restaurants", RootRestaurantViewSet, basename="root-restaurant")
root_router.register("plans", RootPlanViewSet, basename="root-plan")
root_router.register("subscriptions", RootSubscriptionViewSet, basename="root-subscription")
root_router.register("invoices", RootInvoiceViewSet, basename="root-invoice")
root_router.register("payment-requests", signup.RootPaymentRequestViewSet, basename="root-payment-request")
root_router.register("audit-logs", RootAuditLogViewSet, basename="root-audit-log")
root_router.register("website-themes", site.RootThemeViewSet, basename="root-website-theme")
root_router.register("websites", site.RootWebsiteViewSet, basename="root-website")

tenant_router = DefaultRouter()
tenant_router.register("branches", BranchViewSet, basename="branch")
tenant_router.register("users", user_views.UserViewSet, basename="user")
tenant_router.register("plans", PlanViewSet, basename="plan")
tenant_router.register("invoices", InvoiceViewSet, basename="invoice")
tenant_router.register("audit-logs", AuditLogViewSet, basename="audit-log")
# Phase 2: OMS / POS
tenant_router.register("menu/categories", MenuCategoryViewSet, basename="menu-category")
tenant_router.register("menu/modifier-groups", ModifierGroupViewSet, basename="modifier-group")
tenant_router.register("menu/items", MenuItemViewSet, basename="menu-item")
tenant_router.register("menu/branch-settings", BranchMenuItemViewSet, basename="branch-menu-item")
tenant_router.register("floor-areas", FloorAreaViewSet, basename="floor-area")
tenant_router.register("tables", TableViewSet, basename="table")
tenant_router.register("shifts", ShiftViewSet, basename="shift")
tenant_router.register("orders", OrderViewSet, basename="order")
tenant_router.register("kots", KotViewSet, basename="kot")
tenant_router.register("integration-keys", IntegrationKeyViewSet, basename="integration-key")
tenant_router.register("payment-methods", PaymentMethodViewSet, basename="payment-method")
tenant_router.register("reasons", setup.ReasonViewSet, basename="reason")
tenant_router.register("webhooks", integ.WebhookViewSet, basename="webhook")
tenant_router.register("print-agents", integ.PrintAgentViewSet, basename="print-agent")
tenant_router.register("print-jobs", integ.PrintJobViewSet, basename="print-job")
tenant_router.register("payment-requests", signup.PaymentRequestViewSet, basename="payment-request")
tenant_router.register("kitchen-stations", setup.KitchenStationViewSet, basename="kitchen-station")
tenant_router.register("counters", setup.CounterViewSet, basename="counter")
tenant_router.register("recurring-expenses", setup.RecurringExpenseViewSet, basename="recurring-expense")
tenant_router.register("guest-orders", guest.GuestOrderViewSet, basename="guest-order")
tenant_router.register("table-calls", guest.TableCallViewSet, basename="table-call")
tenant_router.register("order-payments", OrderPaymentViewSet, basename="order-payment")
tenant_router.register("web-orders", store.WebOrderViewSet, basename="web-order")
tenant_router.register("website/pages", site.WebsitePageViewSet, basename="website-page")
tenant_router.register("website/gallery", site.WebsiteGalleryViewSet, basename="website-image")
tenant_router.register("website/messages", site.ContactMessageViewSet, basename="website-message")
tenant_router.register("website/slides", site.SlideViewSet, basename="website-slide")
tenant_router.register("website/team", site.TeamViewSet, basename="website-team")
tenant_router.register("website/posts", site.PostViewSet, basename="website-post")
tenant_router.register("deliveries", DeliveryViewSet, basename="delivery")
tenant_router.register("store/zones", store.DeliveryZoneViewSet, basename="delivery-zone")
tenant_router.register("store/closures", store.BranchClosureViewSet, basename="branch-closure")
# Phase 3: inventory & purchasing
tenant_router.register("inventory/units", inv.UnitViewSet, basename="unit")
tenant_router.register("inventory/items", inv.StockItemViewSet, basename="stock-item")
tenant_router.register("inventory/movements", inv.StockMovementViewSet, basename="stock-movement")
tenant_router.register("inventory/recipes", inv.RecipeLineViewSet, basename="recipe-line")
tenant_router.register("inventory/category-ingredients", inv.CategoryIngredientViewSet, basename="category-ingredient")
tenant_router.register("inventory/transfers", inv.StockTransferViewSet, basename="stock-transfer")
tenant_router.register("inventory/counts", inv.StockCountViewSet, basename="stock-count")
tenant_router.register("suppliers", pur.SupplierViewSet, basename="supplier")
tenant_router.register("supplier-payments", pur.SupplierPaymentViewSet, basename="supplier-payment")
tenant_router.register("purchase-orders", pur.PurchaseOrderViewSet, basename="purchase-order")
tenant_router.register("goods-receipts", pur.GoodsReceiptViewSet, basename="goods-receipt")
tenant_router.register("purchase-returns", pur.PurchaseReturnViewSet, basename="purchase-return")
# Phase 4: accounts
tenant_router.register("accounts/chart", acc.AccountViewSet, basename="account")
tenant_router.register("accounts/entries", acc.JournalEntryViewSet, basename="journal-entry")
tenant_router.register("accounts/due-collections", acc.DueCollectionViewSet, basename="due-collection")
tenant_router.register("expenses", ExpenseViewSet, basename="expense")
# Phase 5: HRM & payroll
tenant_router.register("hrm/departments", hrm.DepartmentViewSet, basename="department")
tenant_router.register("hrm/designations", hrm.DesignationViewSet, basename="designation")
tenant_router.register("hrm/shifts", hrm.ShiftPatternViewSet, basename="shift-pattern")
tenant_router.register("hrm/holidays", hrm.HolidayViewSet, basename="holiday")
tenant_router.register("hrm/leave-types", hrm.LeaveTypeViewSet, basename="leave-type")
tenant_router.register("hrm/employees", hrm.EmployeeViewSet, basename="employee")
tenant_router.register("hrm/attendance", hrm.AttendanceViewSet, basename="attendance")
tenant_router.register("hrm/leave", hrm.LeaveRequestViewSet, basename="leave-request")
tenant_router.register("payroll/salaries", pay.SalaryStructureViewSet, basename="salary")
tenant_router.register("payroll/loans", pay.EmployeeLoanViewSet, basename="employee-loan")
tenant_router.register("payroll/runs", pay.PayrollRunViewSet, basename="payroll-run")
tenant_router.register("payroll/payslips", pay.PayslipViewSet, basename="payslip")
# Phase 6: CRM & loyalty
tenant_router.register("crm/customers", crm.CustomerViewSet, basename="customer")
tenant_router.register("crm/tiers", crm.TierViewSet, basename="tier")
tenant_router.register("crm/coupons", crm.CouponViewSet, basename="coupon")
tenant_router.register("offers", offers.OfferViewSet, basename="offer")
tenant_router.register("crm/feedback", crm.FeedbackViewSet, basename="feedback")
tenant_router.register("crm/campaigns", crm.CampaignViewSet, basename="campaign")
tenant_router.register("crm/messages", crm.MessageViewSet, basename="crm-message")
tenant_router.register("crm/reservations", crm.ReservationViewSet, basename="reservation")
# Phase 8: reports & dashboards
tenant_router.register("reports/schedules", rep.ReportScheduleViewSet, basename="report-schedule")

auth_urls = [
    path("login/", user_views.LoginView.as_view(), name="login"),
    path("pin-login/", user_views.PinLoginView.as_view(), name="pin-login"),
    path("refresh/", user_views.RefreshView.as_view(), name="token-refresh"),
    path("logout/", user_views.LogoutView.as_view(), name="logout"),
    path("me/", user_views.MeView.as_view(), name="me"),
    path("me/pin/", user_views.MyPinView.as_view(), name="my-pin"),
    path("change-password/", user_views.ChangePasswordView.as_view(), name="change-password"),
    path("password-reset/", user_views.PasswordResetRequestView.as_view(), name="password-reset"),
    path("password-reset/confirm/", user_views.PasswordResetConfirmView.as_view(), name="password-reset-confirm"),
]

urlpatterns = [
    path("", TemplateView.as_view(template_name="web/landing.html",
                                  extra_context={"page": "landing", "title": "Restaurant management", "script": "landing.js"}),
         name="landing"),
    path("signup/", RedirectView.as_view(url="/#signup", permanent=False)),
    path("api/health/", health, name="health"),
    path("app/", include("apps.web.urls")),
    path("admin/", admin.site.urls),
    path("api/auth/", include(auth_urls)),
    path("api/root/stats/", RootStatsView.as_view(), name="root-stats"),
    path("api/root/settings/", RootPlatformSettingsView.as_view(), name="root-settings"),
    path("api/root/settings/logo/", RootPlatformLogoView.as_view(), name="root-settings-logo"),
    path("api/platform/", PlatformInfoView.as_view(), name="platform-info"),
    path("api/root/", include(root_router.urls)),
    path("api/restaurant/", MyRestaurantView.as_view(), name="my-restaurant"),
    path("api/roles/", user_views.RolesView.as_view(), name="roles"),
    path("api/menu/pos/", PosMenuView.as_view(), name="pos-menu"),
    path("api/menu/export/", menu_tools.MenuExportView.as_view(), name="menu-export"),
    path("api/messaging/", integ.MessagingView.as_view(), name="messaging"),
    path("api/ai/status/", ai.AiStatusView.as_view(), name="ai-status"),
    path("api/ai/menu-description/", ai.MenuDescriptionView.as_view(), name="ai-menu-description"),
    path("api/ai/weekly-summary/", ai.WeeklySummaryView.as_view(), name="ai-weekly-summary"),
    path("api/data-export/", integ.DataExportView.as_view(), name="data-export"),
    path("api/root/storage/", integ.RootStorageView.as_view(), name="root-storage"),
    path("api/print-agent/jobs/", integ.AgentJobsView.as_view(), name="print-agent-jobs"),
    path("api/print-agent/jobs/<int:job_id>/result/", integ.AgentResultView.as_view(), name="print-agent-result"),
    path("api/public/plans/", signup.PublicPlansView.as_view(), name="public-plans"),
    path("api/public/signup/", signup.SignupView.as_view(), name="public-signup"),
    path("api/menu/import/", menu_tools.MenuImportView.as_view(), name="menu-import"),
    path("api/menu/photos/", menu_tools.MenuPhotosView.as_view(), name="menu-photos"),
    path("api/menu/reorder/", menu_tools.MenuReorderView.as_view(), name="menu-reorder"),
    path("api/pos-settings/", PosSettingsView.as_view(), name="pos-settings"),
    path("api/inventory/adjust/", inv.AdjustStockView.as_view(), name="stock-adjust"),
    path("api/inventory/summary/", inv.InventorySummaryView.as_view(), name="inventory-summary"),
    path("api/inventory/food-cost/", inv.FoodCostView.as_view(), name="food-cost"),
    path("api/inventory/branches/", inv.TransferBranchesView.as_view(), name="inventory-branches"),
    path("api/accounts/books/", acc.BooksView.as_view(), name="books"),
    path("api/accounts/close-year/", acc.CloseYearView.as_view(), name="close-year"),
    path("api/accounts/sync/", acc.SyncBooksView.as_view(), name="books-sync"),
    path("api/accounts/reconcile/", acc.ReconcileView.as_view(), name="reconcile"),
    path("api/accounts/pay-supplier/", acc.PaySupplierView.as_view(), name="pay-supplier"),
    path("api/accounts/reports/<slug:report>/", acc.ReportView.as_view(), name="accounts-report"),
    path("api/reports/", rep.ReportListView.as_view(), name="reports"),
    path("api/reports/dashboard/", rep.DashboardView.as_view(), name="dashboard"),
    path("api/crm/settings/", crm.CrmSettingsView.as_view(), name="crm-settings"),
    path("api/crm/overview/", crm.CrmOverviewView.as_view(), name="crm-overview"),
    path("api/crm/run-jobs/", crm.RunJobsView.as_view(), name="crm-run-jobs"),
    path("api/public/feedback/<str:token>/", crm.PublicFeedbackView.as_view(), name="public-feedback"),
    path("api/payments/return/<str:tran_id>/<str:result>/", PaymentReturnView.as_view(), name="payment-return"),
    path("api/payments/ipn/", PaymentIpnView.as_view(), name="payment-ipn"),
    path("api/public/table/<str:token>/", guest.GuestTableView.as_view(), name="guest-table"),
    path("api/public/table/<str:token>/orders/", guest.GuestTableOrderView.as_view(), name="guest-table-orders"),
    path("api/public/table/<str:token>/call/", guest.GuestTableCallView.as_view(), name="guest-table-call"),
    path("api/payments/test-checkout/<str:tran_id>/", TestCheckoutView.as_view(), name="payment-test-checkout"),
    # TB2: online order site (no sign-in) and its settings
    path("r/<slug:slug>/", TemplateView.as_view(template_name="web/shop.html",
                                                extra_context={"page": "shop", "title": "Order online", "script": "shop.js"}),
         name="shop"),
    path("r/<slug:slug>/order/<str:ref>/", TemplateView.as_view(
        template_name="web/shop.html", extra_context={"page": "shop", "title": "Your order", "script": "shop.js"}),
         name="shop-order"),
    path("api/public/store/<slug:slug>/", store.StoreInfoView.as_view(), name="store-info"),
    path("api/public/store/<slug:slug>/menu/", store.StoreMenuView.as_view(), name="store-menu"),
    path("api/public/store/<slug:slug>/quote/", store.StoreQuoteView.as_view(), name="store-quote"),
    path("api/public/store/<slug:slug>/orders/", store.StoreOrderView.as_view(), name="store-orders"),
    path("api/public/store/<slug:slug>/orders/<str:ref>/", store.StoreTrackView.as_view(), name="store-track"),
    path("api/public/store-pay/return/<str:tran_id>/<str:result>/", store.StorePayReturnView.as_view(),
         name="store-pay-return"),
    path("api/public/store-pay/ipn/", store.StorePayIpnView.as_view(), name="store-pay-ipn"),
    path("api/public/store-pay/test/<str:tran_id>/", store.StoreTestCheckoutView.as_view(), name="store-pay-test"),
    path("api/store/settings/", store.OnlineStoreView.as_view(), name="store-settings"),
    path("api/website/", site.WebsiteView.as_view(), name="website"),
    path("api/website/picture/", site.WebsitePictureView.as_view(), name="website-picture"),
    path("", include("apps.website.preview_urls")),
    path("api/screens/settings/", screens.ScreenSettingsView.as_view(), name="screen-settings"),
    path("api/screens/ready-board/", screens.ReadyBoardView.as_view(), name="ready-board"),
    path("api/screens/kiosk/", screens.KioskView.as_view(), name="kiosk"),
    path("api/store/branch/", store.BranchStoreView.as_view(), name="store-branch"),
    path("api/hrm/roster/", hrm.RosterView.as_view(), name="roster"),
    path("api/hrm/roster/copy-week/", hrm.CopyWeekView.as_view(), name="roster-copy"),
    path("api/hrm/check-points/", hrm.AttendancePointView.as_view(), name="check-points"),
    path("api/hrm/settings/", hrm.HrSettingsView.as_view(), name="hr-settings"),
    path("api/hrm/me/", hrm.MeView.as_view(), name="hr-me"),
    path("api/hrm/me/check-<str:direction>/", hrm.MyCheckView.as_view(), name="hr-me-check"),
    path("api/hrm/me/attendance/", hrm.MyAttendanceView.as_view(), name="hr-me-attendance"),
    path("api/hrm/me/leave/", hrm.MyLeaveView.as_view(), name="hr-me-leave"),
    path("api/hrm/me/leave/<int:pk>/cancel/", hrm.MyLeaveCancelView.as_view(), name="hr-me-leave-cancel"),
    path("api/hrm/me/payslips/<int:pk>/", pay.MyPayslipView.as_view(), name="hr-me-payslip"),
    path("api/integrations/menu/", IntegrationMenuView.as_view(), name="integration-menu"),
    path("api/integrations/orders/", IntegrationOrderView.as_view(), name="integration-orders"),
    path("api/integrations/orders/<str:external_ref>/", IntegrationOrderStatusView.as_view(),
         name="integration-order-status"),
    path("api/", include(tenant_router.urls)),
    # after the router, so /api/reports/schedules/ is not taken for a report key
    path("api/reports/<slug:key>/", rep.ReportView.as_view(), name="report"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

admin.site.site_header = "RMS Admin"
admin.site.site_title = "RMS Admin"
