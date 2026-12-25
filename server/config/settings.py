"""Settings come from the environment.

The defaults are the safe ones for a live server.
"""

from pathlib import Path

import environ
from celery.schedules import crontab
from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP

from .tracking import start_tracking

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
env.read_env(BASE_DIR / ".env")

DEBUG = env.bool("DEBUG", default=False)
SECRET_KEY = env("SECRET_KEY")
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=[])
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=[])
if render_host := env(
    "RENDER_EXTERNAL_HOSTNAME", default=""
):  # Set by Render itself.
    ALLOWED_HOSTS.append(render_host)
    CSRF_TRUSTED_ORIGINS.append(f"https://{render_host}")

# Each of these opens something to the public, so each is off unless
# switched on.
REGISTRATION_OPEN = env.bool("REGISTRATION_OPEN", default=False)
ADMIN_ENABLED = env.bool("ADMIN_ENABLED", default=DEBUG)
# Shown on the privacy page. Registration stays closed without it.
CONTACT_EMAIL = env("CONTACT_EMAIL", default="")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "accounts",
    "workspaces",
    "billing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ]
        },
    }
]

DATABASES = {"default": env.db("DATABASE_URL")}
DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = (
    True  # Lets a pooled database address work too.
)

# Redis carries the background jobs and the rate limit counters. Without
# it the site still works: counters stay in process memory, and
# "manage.py run_billing" does the jobs.
REDIS_URL = env("REDIS_URL", default="")
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }

CELERY_BROKER_URL = REDIS_URL or "memory://"
CELERY_TASK_IGNORE_RESULT = True  # The database holds the results.
# If a worker dies, its task runs again. Every task is safe to repeat.
CELERY_TASK_ACKS_LATE = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_TIME_LIMIT = 60 * 30
CELERY_TIMEZONE = "UTC"
CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP = True
# Hourly, although billing is daily, so one missed run delays an invoice
# by an hour and not a day. "expires" drops runs that waited too long,
# so a returning worker does not face a pile of old ones.
CELERY_BEAT_SCHEDULE = {
    "renew": {
        "task": "billing.tasks.renew_subscriptions",
        "schedule": crontab(minute=5),
        "options": {"expires": 3000},
    },
    "remind": {
        "task": "billing.tasks.queue_reminders",
        "schedule": crontab(minute=20),
        "options": {"expires": 3000},
    },
    "send": {
        "task": "billing.tasks.send_emails",
        "schedule": 60,
        "options": {"expires": 50},
    },
    "events": {
        "task": "billing.tasks.process_payment_events",
        "schedule": 60,
        "options": {"expires": 50},
    },
    "reconcile": {
        "task": "billing.tasks.reconcile_payments",
        "schedule": crontab(minute="*/10"),
        "options": {"expires": 500},
    },
}

# Where customers reach the site. Payment links in emails start with
# this.
SITE_URL = env(
    "SITE_URL",
    default=(
        f"https://{render_host}" if render_host else "http://localhost:5670"
    ),
).rstrip("/")

# Online payments work only in development, with a test key. Live keys
# are refused, because money for many businesses would arrive in one
# Paystack account. A live server ignores even a test key, or anyone
# could settle a real invoice with a test card.
PAYSTACK_SECRET_KEY = env("PAYSTACK_SECRET_KEY", default="")
PAYSTACK_WEBHOOK_SECRET = env("PAYSTACK_WEBHOOK_SECRET", default="")
PAYSTACK_URL = env("PAYSTACK_URL", default="https://api.paystack.co").rstrip(
    "/"
)
if PAYSTACK_SECRET_KEY and not PAYSTACK_SECRET_KEY.startswith("sk_test_"):
    raise ImproperlyConfigured(
        "PAYSTACK_SECRET_KEY must be a test key, starting with sk_test_."
    )
if not DEBUG:
    PAYSTACK_SECRET_KEY = ""
if PAYSTACK_URL != "https://api.paystack.co" and not DEBUG:
    raise ImproperlyConfigured(
        "PAYSTACK_URL can only be changed in development."
    )

# Without one of these, nothing is sent and emails wait in the database.
# Brevo works where the usual mail ports are blocked, as on free Render.
MAILERS = {}
EMAILS_PER_DAY = env.int("EMAILS_PER_DAY", default=300)
EMAILS_PER_WORKSPACE = env.int("EMAILS_PER_WORKSPACE", default=50)
DEFAULT_FROM_EMAIL = env(
    "DEFAULT_FROM_EMAIL", default="billing@tidebill.example"
)
if env("BREVO_API_KEY", default=""):
    MAILERS["default"] = {
        "BACKEND": "config.brevo.BrevoBackend",
        "OPTIONS": {"api_key": env("BREVO_API_KEY")},
    }
elif env("EMAIL_URL", default=""):
    _mail = env.email_url("EMAIL_URL")
    MAILERS["default"] = {"BACKEND": _mail["EMAIL_BACKEND"]}
    if _mail["EMAIL_BACKEND"].endswith("smtp.EmailBackend"):
        MAILERS["default"]["OPTIONS"] = {
            "host": _mail["EMAIL_HOST"],
            "port": _mail["EMAIL_PORT"] or 587,
            "username": _mail["EMAIL_HOST_USER"] or "",
            "password": _mail["EMAIL_HOST_PASSWORD"] or "",
            "use_tls": _mail.get("EMAIL_USE_TLS", False),
            "use_ssl": _mail.get("EMAIL_USE_SSL", False),
            "timeout": 15,
        }

AUTH_USER_MODEL = "accounts.User"
PASSWORD_RESET_TIMEOUT = 60 * 60
AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": (
            "django.contrib.auth.password_validation."
            "UserAttributeSimilarityValidator"
        )
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation.MinimumLengthValidator"
        ),
        "OPTIONS": {"min_length": 10},
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation.CommonPasswordValidator"
        )
    },
    {
        "NAME": (
            "django.contrib.auth.password_validation.NumericPasswordValidator"
        )
    },
]

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "rest_framework.authentication.SessionAuthentication"
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated"
    ],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_PAGINATION_CLASS": "config.pagination.Pages",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "DEFAULT_THROTTLE_RATES": {
        # The first five are shared by all visitors. See NUM_PROXIES.
        "sign_in": "60/min",
        "sign_up": "30/hour",
        "forgot_password": "30/hour",
        "link": "60/min",
        "invitation": "30/min",
        "sign_in_account": "20/hour",
        "confirm": "10/min",
        "send_email": "30/hour",
        "invite": "20/hour",
        "api_key": "120/min",
        "pay_page": "120/min",
        "pay_action": "30/min",
    },
    # How many proxies to trust when finding a visitor's address. With
    # 0, visitors behind a proxy share one limit. Set it only when sure:
    # too high a number lets anyone dodge the limits.
    "NUM_PROXIES": env.int("NUM_PROXIES", default=0),
}
SPECTACULAR_SETTINGS = {
    "TITLE": "Tidebill API",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {
        "SubscriptionStatusEnum": "billing.models.Subscription.Status",
        "InvoiceStatusEnum": "billing.models.Invoice.Status",
        "EmailStatusEnum": "billing.models.Email.Status",
        "PaymentStatusEnum": "billing.models.Payment.Status",
        "RefundStatusEnum": "billing.models.Refund.Status",
        "EmailKindEnum": "billing.models.Email.Kind",
        "RoleEnum": "workspaces.models.Role",
        "LedgerKindEnum": "billing.models.LedgerEntry.Kind",
    },
}

LANGUAGE_CODE = "en-gb"
TIME_ZONE = "UTC"
USE_TZ = True
STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"

# On a live server Django also serves the built interface, so everything
# shares one address.
FRONTEND_DIST = env.path(
    "FRONTEND_DIST", default=str(BASE_DIR.parent / "web" / "dist")
)
if Path(FRONTEND_DIST).is_dir():
    WHITENOISE_ROOT = str(FRONTEND_DIST)


def WHITENOISE_IMMUTABLE_FILE_TEST(path, url):  # noqa: N802
    return url.startswith(
        "/assets/"
    )  # Vite puts a hash of the contents in these names.


# The browser runs only our own scripts and talks only to our own
# server.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:"],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.NONE],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
if not DEBUG:
    SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
    SECURE_PROXY_SSL_HEADER = (
        ("HTTP_X_FORWARDED_PROTO", "https")
        if env.bool("BEHIND_PROXY", False)
        else None
    )
    SECURE_HSTS_SECONDS = 60 * 60 * 24 * 30
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True

# Unexpected errors are sent to Sentry when this is set, without
# personal data.
if env("SENTRY_DSN", default=""):
    start_tracking(
        env("SENTRY_DSN"), environment="development" if DEBUG else "live"
    )

# Without this, Django writes errors nowhere when DEBUG is off.
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "plain": {"format": "{levelname} {name}: {message}", "style": "{"}
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "plain"}
    },
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "django": {
            "handlers": ["console"],
            "level": "INFO",
            "propagate": False,
        }
    },
}
