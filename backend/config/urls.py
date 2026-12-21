"""
RMS URL map

/api/auth/...   login, PIN login, refresh, logout, me, passwords
/api/root/...   platform Root admin: restaurants, plans, invoices, stats, audit logs
/api/...        restaurant side: my restaurant, branches, users, roles, plans, invoices, audit logs
/api/docs/      Swagger UI
"""
from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework.routers import DefaultRouter

from apps.core.views import AuditLogViewSet, RootAuditLogViewSet
from apps.subscriptions.views import InvoiceViewSet, PlanViewSet, RootInvoiceViewSet, RootPlanViewSet
from apps.tenants.views import BranchViewSet, MyRestaurantView, RootRestaurantViewSet, RootStatsView
from apps.users import views as user_views

root_router = DefaultRouter()
root_router.register("restaurants", RootRestaurantViewSet, basename="root-restaurant")
root_router.register("plans", RootPlanViewSet, basename="root-plan")
root_router.register("invoices", RootInvoiceViewSet, basename="root-invoice")
root_router.register("audit-logs", RootAuditLogViewSet, basename="root-audit-log")

tenant_router = DefaultRouter()
tenant_router.register("branches", BranchViewSet, basename="branch")
tenant_router.register("users", user_views.UserViewSet, basename="user")
tenant_router.register("plans", PlanViewSet, basename="plan")
tenant_router.register("invoices", InvoiceViewSet, basename="invoice")
tenant_router.register("audit-logs", AuditLogViewSet, basename="audit-log")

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
    path("admin/", admin.site.urls),
    path("api/auth/", include(auth_urls)),
    path("api/root/stats/", RootStatsView.as_view(), name="root-stats"),
    path("api/root/", include(root_router.urls)),
    path("api/restaurant/", MyRestaurantView.as_view(), name="my-restaurant"),
    path("api/roles/", user_views.RolesView.as_view(), name="roles"),
    path("api/", include(tenant_router.urls)),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]

admin.site.site_header = "RMS Admin"
admin.site.site_title = "RMS Admin"
