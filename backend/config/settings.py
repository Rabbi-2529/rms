"""
RMS (Restaurant Management System) - Django settings.

Values come from environment variables (or backend/.env). See .env.example.
"""
import os
import sys
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    return os.getenv(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


def env_list(name, default=""):
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "dev-insecure-key-change-me-in-production")
DEBUG = env_bool("DJANGO_DEBUG", True)

# Public demo: show the demo accounts' sign-in on the main and login pages (see apps/users/demo.py).
# On by default only while DEBUG is on; set DJANGO_DEMO_LOGIN=true on a public demo server.
DEMO_LOGIN = env_bool("DJANGO_DEMO_LOGIN", DEBUG)
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"
if not DEBUG and (SECRET_KEY.startswith("dev-insecure") or len(SECRET_KEY) < 40):
    from django.core.exceptions import ImproperlyConfigured

    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY to a long random value (50+ characters) in production.")
# Restaurant websites live on <slug>.<WEBSITE_BASE_DOMAIN> (e.g. demo-kitchen.rmsapp.com) and on custom domains
# that root has connected. In development <slug>.localhost works without any DNS set-up.
WEBSITE_BASE_DOMAIN = os.environ.get("WEBSITE_BASE_DOMAIN", "localhost" if DEBUG else "")

from apps.website.hosts import AllowedHosts  # noqa: E402  (adds the website domains; others stay refused)

ALLOWED_HOSTS = AllowedHosts(env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1"))

INSTALLED_APPS = [
    "daphne",  # ASGI runserver (websockets for the kitchen display)
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    # Third party
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "django_filters",
    "drf_spectacular",
    "channels",
    # RMS apps (Phase 1)
    "apps.core",
    "apps.users",
    "apps.tenants",
    "apps.subscriptions",
    # Phase 2: OMS / POS
    "apps.menu",
    "apps.tables",
    "apps.guest",
    "apps.store",
    "apps.website",
    "apps.delivery",
    "apps.integrations",
    "apps.shifts",
    "apps.orders",
    "apps.inventory",
    "apps.purchases",
    "apps.accounts",
    "apps.expenses",
    "apps.hrm",
    "apps.payroll",
    "apps.crm",
    "apps.offers",  # after crm: its order-completed hook needs the customer crm links
    "apps.reports",
    # Web application (HTML/CSS/JS)
    "apps.web",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "apps.website.middleware.WebsiteHostMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.platform",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# Database: PostgreSQL when POSTGRES_DB is set, otherwise SQLite for quick local development.
if os.getenv("POSTGRES_DB"):
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.getenv("POSTGRES_DB"),
            "USER": os.getenv("POSTGRES_USER", "postgres"),
            "PASSWORD": os.getenv("POSTGRES_PASSWORD", ""),
            "HOST": os.getenv("POSTGRES_HOST", "localhost"),
            "PORT": os.getenv("POSTGRES_PORT", "5432"),
            "CONN_MAX_AGE": 60,
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_USER_MODEL = "users.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = os.getenv("TIME_ZONE", "UTC")
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Django REST Framework
# ---------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.SearchFilter",
        "rest_framework.filters.OrderingFilter",
    ),
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination",
    "PAGE_SIZE": 25,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    # Every API call is also counted per signed-in user / per IP address (Phase 9).
    # Views with their own scope (login, guests, sign-up...) use only that scope.
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "anon": None if TESTING else os.getenv("ANON_THROTTLE_RATE", "120/min"),
        "user": None if TESTING else os.getenv("USER_THROTTLE_RATE", "1200/min"),
        # Login, PIN login and password reset endpoints.
        "auth": os.getenv("AUTH_THROTTLE_RATE", "20/min"),
        # Guests ordering from the table QR code (per IP address).
        "guest": os.getenv("GUEST_THROTTLE_RATE", "60/min"),
        # Public self sign-up (per IP address), print agents polling, owners' data export (TB6).
        "signup": os.getenv("SIGNUP_THROTTLE_RATE", "5/hour"),
        "agent": os.getenv("AGENT_THROTTLE_RATE", "120/min"),
        "export": os.getenv("EXPORT_THROTTLE_RATE", "10/hour"),
        "ai": os.getenv("AI_THROTTLE_RATE", "30/hour"),
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=int(os.getenv("JWT_ACCESS_MINUTES", "30"))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(os.getenv("JWT_REFRESH_DAYS", "7"))),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "RMS API",
    "DESCRIPTION": "Restaurant Management System - multi-tenant API (Root, Restaurants, Branches, Users, Plans).",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "CampaignChannelEnum": "apps.crm.models.Campaign.Channel",
        "MessagingChannelEnum": "apps.integrations.models.MessagingSettings.Channel",
        "ManualPaymentMethodEnum": "apps.subscriptions.models.PaymentRequest.Method",
        "SupplierPaymentMethodEnum": "apps.purchases.models.SupplierPayment.Method",
        "LanguageEnum": "apps.users.models.User.Language",
        "ModuleEnum": "apps.users.roles.ALL_MODULES",
        "PaymentMethodEnum": "apps.orders.models.Payment.Method",
        "PaymentKindEnum": "apps.orders.models.PaymentMethod.KINDS",
        "TableCallKindEnum": "apps.guest.models.TableCall.Kind",
        "WebOrderTypeEnum": "apps.store.models.WEB_ORDER_TYPES",
        "WebPaymentStatusEnum": "apps.store.models.WebOrder.PaymentStatus",
        "OrderPaymentStatusEnum": "apps.orders.models.Order.PaymentStatus",
        "OrderTypeEnum": "apps.orders.models.Order.Type",
        "AttendanceSourceEnum": "apps.hrm.models.Attendance.Source",
        "OrderSourceEnum": "apps.orders.models.Order.Source",
        "OrderStatusEnum": "apps.orders.models.Order.Status",
        "KotStatusEnum": "apps.orders.models.Kot.Status",
        "KitchenStatusEnum": "apps.orders.models.OrderItem.KitchenStatus",
        "TableStatusEnum": "apps.tables.models.Table.Status",
        "ShiftStatusEnum": "apps.shifts.models.Shift.Status",
        "SubscriptionStatusEnum": "apps.subscriptions.models.Subscription.Status",
        "InvoiceStatusEnum": "apps.subscriptions.models.Invoice.Status",
        "ReservationStatusEnum": "apps.crm.models.Reservation.Status",
        "CampaignStatusEnum": "apps.crm.models.Campaign.Status",
        "CouponTypeEnum": "apps.crm.models.Coupon.Type",
        "OrderDiscountTypeEnum": "apps.orders.models.Order.DiscountType",
    },
}

# Channels (real-time kitchen display / POS updates). Redis in production, in-memory for dev.
if os.getenv("REDIS_URL"):
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [os.getenv("REDIS_URL")]},
        }
    }
else:
    CHANNEL_LAYERS = {"default": {"BACKEND": "channels.layers.InMemoryChannelLayer"}}

# CORS for the React web admin and Flutter apps
CORS_ALLOW_ALL_ORIGINS = DEBUG
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "")

# Email (console backend in development)
EMAIL_BACKEND = os.getenv("EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "no-reply@rms.local")
# SMTP (EMAIL_BACKEND=django.core.mail.backends.smtp.EmailBackend)
EMAIL_HOST = os.getenv("EMAIL_HOST", "localhost")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)

# CRM messages: "console" writes SMS to the log (development); in production set a dotted path to a
# function(to, body) that calls your SMS gateway, e.g. "myproject.sms.send".
SMS_BACKEND = os.getenv("SMS_BACKEND", "console")
# Public address printed in receipt rating links (empty = the address the request came in on)
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "").rstrip("/")

# ---------------------------------------------------------------------------
# RMS settings
# ---------------------------------------------------------------------------
RMS = {
    # Days after the paid period ends during which the restaurant can still work normally.
    "SUBSCRIPTION_GRACE_DAYS": int(os.getenv("SUBSCRIPTION_GRACE_DAYS", "7")),
    # Default currency for new restaurants.
    "DEFAULT_CURRENCY": os.getenv("DEFAULT_CURRENCY", "USD"),
    # Front-end page that receives ?uid=...&token=... for password reset.
    "PASSWORD_RESET_URL": os.getenv("PASSWORD_RESET_URL", "http://localhost:3000/reset-password"),
    # Public address of this site (https://...), used in table QR codes and payment links.
    # Empty = the address the request came in on (fine on a real domain, not on localhost).
    "SITE_URL": os.getenv("SITE_URL", "").rstrip("/"),
    # Public sign-up page with a free trial (TB6). Off = only Root creates restaurants.
    "SELF_SIGNUP": env_bool("SELF_SIGNUP", True),
    # Webhooks to private / local addresses (development only), and sending messages / webhooks in the request
    # thread instead of a background thread (tests).
    "WEBHOOK_ALLOW_PRIVATE": env_bool("WEBHOOK_ALLOW_PRIVATE", DEBUG),
    "SEND_INLINE": env_bool("SEND_INLINE", TESTING),
    # Optional AI helpers (menu descriptions, weekly summary): Claude API key and model.
    "ANTHROPIC_API_KEY": os.getenv("ANTHROPIC_API_KEY", ""),
    "AI_MODEL": os.getenv("AI_MODEL", "claude-opus-5-5"),
    # Online payment of subscription invoices (apps/subscriptions/gateways.py).
    "PAYMENTS": {
        # "sslcommerz", "test" (development only) or "" (off: invoices are paid by transfer and marked by Root)
        "GATEWAY": os.getenv("PAYMENT_GATEWAY", "test" if DEBUG else ""),
        "CURRENCY": os.getenv("PAYMENT_CURRENCY", "BDT"),
        "SSLCOMMERZ_STORE_ID": os.getenv("SSLCOMMERZ_STORE_ID", ""),
        "SSLCOMMERZ_STORE_PASSWORD": os.getenv("SSLCOMMERZ_STORE_PASSWORD", ""),
        "SSLCOMMERZ_SANDBOX": env_bool("SSLCOMMERZ_SANDBOX", True),
        # Public address of this site, for the gateway's return / IPN links (empty = the address used)
        "SITE_URL": os.getenv("SITE_URL", "").rstrip("/"),
    },
}

# ---------------------------------------------------------------- security (Phase 9) --
# Browser hardening that is safe everywhere.
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SESSION_COOKIE_HTTPONLY = True
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS", "")
# Uploads: the largest request body kept in memory; bigger files go to a temp file.
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_PERMISSIONS = 0o640

if not DEBUG:
    # Behind Nginx (deploy/nginx.conf), which ends HTTPS and sets X-Forwarded-Proto.
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
    SECURE_REDIRECT_EXEMPT = [r"^api/health/$"]   # the container health check talks plain HTTP
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Browsers remember to use HTTPS only. Start small; raise to a year once HTTPS is stable.
    SECURE_HSTS_SECONDS = int(os.getenv("SECURE_HSTS_SECONDS", "3600"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = env_bool("SECURE_HSTS_INCLUDE_SUBDOMAINS", False)
    SECURE_HSTS_PRELOAD = False

# Error reports to Sentry (optional): set SENTRY_DSN and `pip install sentry-sdk`.
SENTRY_DSN = os.getenv("SENTRY_DSN", "")
if SENTRY_DSN and not TESTING:
    try:
        import sentry_sdk

        sentry_sdk.init(dsn=SENTRY_DSN, environment=os.getenv("SENTRY_ENVIRONMENT", "production"),
                        traces_sample_rate=float(os.getenv("SENTRY_TRACES_RATE", "0")),
                        send_default_pii=False)   # no user names, IPs or request bodies
    except ImportError:   # the package is optional
        pass

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": os.getenv("LOG_LEVEL", "INFO")},
    "loggers": {"django.request": {"level": "ERROR" if TESTING else "WARNING"}, "django.db.backends": {"level": "WARNING"}},
}
