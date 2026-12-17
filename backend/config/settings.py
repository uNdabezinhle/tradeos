"""Django settings for TRADΞOS."""

from __future__ import annotations

import os
import sys
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

SECRET_KEY = os.environ.get(
    "SECRET_KEY", "dev-only-insecure-key-change-me-32b-min"
)
DEBUG = os.environ.get("DEBUG", "True").lower() in ("1", "true", "yes")
# pytest-django sets this when running tests
TESTING = "pytest" in sys.modules or os.environ.get("PYTEST_CURRENT_TEST") is not None

# Production must never boot with DEBUG=True (NFR / deployment runbook).
if not DEBUG and SECRET_KEY.startswith("dev-only-insecure"):
    sys.stderr.write("FATAL: Refuse to start production with default SECRET_KEY.\n")
    sys.exit(1)

if os.environ.get("ENFORCE_DEBUG_FALSE", "").lower() in ("1", "true") and DEBUG:
    sys.stderr.write("FATAL: DEBUG=True is not allowed in this environment.\n")
    sys.exit(1)

ALLOWED_HOSTS = [
    h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()
]

INSTALLED_APPS = [
    "daphne",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "corsheaders",
    "channels",
    "accounts",
    "wallet",
    "bots",
    "brokers",
    "realtime",
    "billing",
    "ops",
    "api_public",
    "marketplace",
    "pools",
    "notifications",
    "tax",
    "competitions",
    "markets",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
ASGI_APPLICATION = "config.asgi.application"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

# ---------------------------------------------------------------------------
# Database — Postgres when DATABASE_URL set; SQLite for local/CI default.
# ---------------------------------------------------------------------------
_database_url = os.environ.get("DATABASE_URL", "").strip()
if _database_url:
    _u = urlparse(_database_url)
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": _u.path.lstrip("/"),
            "USER": _u.username or "",
            "PASSWORD": _u.password or "",
            "HOST": _u.hostname or "",
            "PORT": str(_u.port or 5432),
        }
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

AUTH_USER_MODEL = "accounts.User"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

LANGUAGE_CODE = "en-za"
TIME_ZONE = "Africa/Johannesburg"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# DRF / JWT
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# Keycloak (OIDC). Runs side by side with the legacy Django JWT login while
# users migrate; set LEGACY_AUTH_ENABLED=False to switch the old login off.
# ---------------------------------------------------------------------------
def _env_bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


KEYCLOAK_ENABLED = _env_bool("KEYCLOAK_ENABLED", False)
LEGACY_AUTH_ENABLED = _env_bool("LEGACY_AUTH_ENABLED", True)
# Internal URL the API uses for JWKS + Admin API (e.g. http://keycloak:8080)
KEYCLOAK_SERVER_URL = os.environ.get("KEYCLOAK_SERVER_URL", "http://localhost:8180").rstrip("/")
# Public URL browsers use; tokens carry iss = <public>/realms/<realm>
KEYCLOAK_PUBLIC_URL = os.environ.get("KEYCLOAK_PUBLIC_URL", KEYCLOAK_SERVER_URL).rstrip("/")
KEYCLOAK_REALM = os.environ.get("KEYCLOAK_REALM", "tradeos")
KEYCLOAK_AUDIENCE = os.environ.get("KEYCLOAK_AUDIENCE", "tradeos-api")
KEYCLOAK_APP_CLIENT_ID = os.environ.get("KEYCLOAK_APP_CLIENT_ID", "tradeos-app")
KEYCLOAK_ADMIN_CLIENT_ID = os.environ.get("KEYCLOAK_ADMIN_CLIENT_ID", "tradeos-backend")
KEYCLOAK_ADMIN_CLIENT_SECRET = os.environ.get("KEYCLOAK_ADMIN_CLIENT_SECRET", "")
KEYCLOAK_TIMEOUT_SECONDS = float(os.environ.get("KEYCLOAK_TIMEOUT_SECONDS", "5"))

if not (KEYCLOAK_ENABLED or LEGACY_AUTH_ENABLED):
    sys.stderr.write("FATAL: enable KEYCLOAK_ENABLED or LEGACY_AUTH_ENABLED.\n")
    sys.exit(1)

REST_FRAMEWORK = {
    # Both are always installed; each checks its flag per request.
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "accounts.keycloak.KeycloakAuthentication",
        "accounts.keycloak.LegacyJWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("rest_framework.permissions.IsAuthenticated",),
    "DEFAULT_THROTTLE_CLASSES": [
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "anon": "20/min",
        "user": "240/min",
        # Password re-checks / changes against Keycloak (per user)
        "account_sensitive": "10/min",
    },
    "EXCEPTION_HANDLER": "config.exceptions.tradeos_exception_handler",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=30),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=14),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "AUTH_HEADER_TYPES": ("Bearer",),
}

CORS_ALLOWED_ORIGINS = [
    o.strip()
    for o in os.environ.get(
        "CORS_ALLOWED_ORIGINS",
        "http://localhost:3000,http://localhost:8080,http://127.0.0.1:8080,"
        "http://localhost:5000,http://127.0.0.1:5000",
    ).split(",")
    if o.strip()
]
# Flutter web / local tools often use ephemeral ports in DEBUG.
CORS_ALLOW_ALL_ORIGINS = DEBUG

# ---------------------------------------------------------------------------
# Redis / Channels / Celery
# ---------------------------------------------------------------------------
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
CELERY_BROKER_URL = os.environ.get("CELERY_BROKER_URL", REDIS_URL)

CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
        "LOCATION": "tradeos",
    }
}
CELERY_RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", REDIS_URL)
CELERY_TASK_ALWAYS_EAGER = os.environ.get("CELERY_TASK_ALWAYS_EAGER", "False").lower() in (
    "1",
    "true",
)
CELERY_TIMEZONE = TIME_ZONE

# Prefer Redis channel layer when USE_REDIS_CHANNEL_LAYER or non-DEBUG with REDIS.
_use_redis_channels = os.environ.get("USE_REDIS_CHANNEL_LAYER", "").lower() in (
    "1",
    "true",
) or (not DEBUG and not TESTING and os.environ.get("REDIS_URL"))
if _use_redis_channels:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels_redis.core.RedisChannelLayer",
            "CONFIG": {"hosts": [REDIS_URL]},
        }
    }
else:
    CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        }
    }

if (
    not TESTING
    and (
        os.environ.get("REDIS_CACHE", "").lower() in ("1", "true")
        or _use_redis_channels
    )
):
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }

# ---------------------------------------------------------------------------
# Credential encryption (Fernet). Key lives outside the DB.
# ---------------------------------------------------------------------------
CREDENTIAL_KEY = os.environ.get("CREDENTIAL_KEY", "")

# Live trading double-gate (Phase 2). Both must be true for live orders.
LIVE_TRADING_ENABLED = os.environ.get("LIVE_TRADING_ENABLED", "False").lower() in (
    "1",
    "true",
)
# Legal review complete — set only after counsel sign-off (doc 10).
LEGAL_LIVE_APPROVED = os.environ.get("LEGAL_LIVE_APPROVED", "False").lower() in (
    "1",
    "true",
)

# Billing / Paystack+Stripe — off until legal review; dry-run activate in DEBUG only.
BILLING_ENABLED = os.environ.get("BILLING_ENABLED", "False").lower() in ("1", "true")
# Sandbox: call Paystack test API when secret starts with sk_test_ OR flag set.
# Still not production live money without counsel + BILLING_ENABLED.
# Exchange referral links shown in the app (https:// only; empty = hidden)
BINANCE_REFERRAL_URL = os.environ.get("BINANCE_REFERRAL_URL", "")
LUNO_REFERRAL_URL = os.environ.get("LUNO_REFERRAL_URL", "")
ALPACA_REFERRAL_URL = os.environ.get("ALPACA_REFERRAL_URL", "")
METAAPI_REFERRAL_URL = os.environ.get("METAAPI_REFERRAL_URL", "")
PAYSTACK_SANDBOX = os.environ.get("PAYSTACK_SANDBOX", "False").lower() in ("1", "true")
PAYSTACK_PUBLIC_KEY = os.environ.get("PAYSTACK_PUBLIC_KEY", "")
PAYSTACK_SECRET_KEY = os.environ.get("PAYSTACK_SECRET_KEY", "")

# Wallet funding (Paystack ZAR in/out, credited as USDT). Real money needs all of
# WALLET_FUNDING_ENABLED + BILLING_ENABLED + LEGAL_LIVE_APPROVED and a live key;
# with a Paystack test key it runs as a sandbox.
WALLET_FUNDING_ENABLED = os.environ.get("WALLET_FUNDING_ENABLED", "False").lower() in (
    "1", "true",
)
WALLET_FX_SPREAD_PCT = os.environ.get("WALLET_FX_SPREAD_PCT", "1")
WALLET_USDT_ZAR_FALLBACK = os.environ.get("WALLET_USDT_ZAR_FALLBACK", "")
WALLET_MIN_DEPOSIT_ZAR = os.environ.get("WALLET_MIN_DEPOSIT_ZAR", "100")
WALLET_MAX_DEPOSIT_ZAR = os.environ.get("WALLET_MAX_DEPOSIT_ZAR", "50000")
WALLET_MIN_WITHDRAWAL_USDT = os.environ.get("WALLET_MIN_WITHDRAWAL_USDT", "10")
WALLET_MAX_WITHDRAWAL_USDT_PER_DAY = os.environ.get("WALLET_MAX_WITHDRAWAL_USDT_PER_DAY", "5000")
# Demo cash (bookkeeping credit to try bots). Always on in DEBUG; on servers it
# needs DEMO_CASH_ENABLED and turns itself off if any real-money flag is on.
DEMO_CASH_ENABLED = os.environ.get("DEMO_CASH_ENABLED", "False").lower() in ("1", "true", "yes")
DEMO_CASH_MAX_SEED = os.environ.get("DEMO_CASH_MAX_SEED", "10000")
DEMO_CASH_MAX_BALANCE = os.environ.get("DEMO_CASH_MAX_BALANCE", "100000")
STRIPE_PUBLISHABLE_KEY = os.environ.get("STRIPE_PUBLISHABLE_KEY", "")
STRIPE_SECRET_KEY = os.environ.get("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = os.environ.get("STRIPE_WEBHOOK_SECRET", "")

# Binance public data — testnet by default (safer for staging).
# Community pools: members fund one bot and own units of it. Real money is off
# until legal sign-off (pooling others' money is regulated: CISCA / FSCA).
POOLS_LIVE_ENABLED = os.environ.get("POOLS_LIVE_ENABLED", "False").lower() in ("1", "true", "yes")
POOLS_MAX_PERFORMANCE_FEE_PCT = os.environ.get("POOLS_MAX_PERFORMANCE_FEE_PCT", "30")
POOLS_VOTE_DAYS = int(os.environ.get("POOLS_VOTE_DAYS", "3"))

# Marketplace: creators set their own commission (% of copiers' profits above
# a high-water mark) up to the cap; the platform keeps a share of each charge.
MARKETPLACE_MAX_COMMISSION_PCT = os.environ.get("MARKETPLACE_MAX_COMMISSION_PCT", "50")
MARKETPLACE_PLATFORM_SHARE_PCT = os.environ.get("MARKETPLACE_PLATFORM_SHARE_PCT", "20")
# A bot needs this much track record before it can be listed.
MARKETPLACE_MIN_DAYS = int(os.environ.get("MARKETPLACE_MIN_DAYS", "7"))
MARKETPLACE_MIN_TRADES = int(os.environ.get("MARKETPLACE_MIN_TRADES", "10"))
# Unpaid commission older than this blocks new copies and promotions to live.
MARKETPLACE_GRACE_DAYS = int(os.environ.get("MARKETPLACE_GRACE_DAYS", "7"))

# Optional server-wide MetaApi account for MetaTrader market data when a user
# hasn't connected their own (demo/staging). Users' own credentials win.
METAAPI_TOKEN = os.environ.get("METAAPI_TOKEN", "")
METAAPI_ACCOUNT_ID = os.environ.get("METAAPI_ACCOUNT_ID", "")
METAAPI_REGION = os.environ.get("METAAPI_REGION", "new-york")

# Where paper/simulated bots get prices: "binance" = real public mainnet data
# (read-only, no keys; fills stay simulated), "" = fixed synthetic price.
PAPER_MARKET_DATA = os.environ.get("PAPER_MARKET_DATA", "binance")
BINANCE_TESTNET = os.environ.get("BINANCE_TESTNET", "True").lower() in ("1", "true", "yes")

SENTRY_DSN = os.environ.get("SENTRY_DSN", "")
ALERT_WEBHOOK_URL = os.environ.get("ALERT_WEBHOOK_URL", "")
JSON_LOGS = os.environ.get("JSON_LOGS", "False").lower() in ("1", "true")

if SENTRY_DSN and not TESTING:
    try:
        import sentry_sdk
        from sentry_sdk.integrations.django import DjangoIntegration

        sentry_sdk.init(
            dsn=SENTRY_DSN,
            integrations=[DjangoIntegration()],
            traces_sample_rate=0.05,
            send_default_pii=False,
        )
    except Exception:
        pass

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "structured": {
            "format": "%(asctime)s %(levelname)s %(name)s %(message)s",
        },
        "json": {
            "()": "ops.logging_json.JsonFormatter",
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json" if JSON_LOGS else "structured",
        }
    },
    "loggers": {
        "httpx": {"level": "WARNING"},
        "httpcore": {"level": "WARNING"},
        "bots": {"level": "INFO", "handlers": ["console"], "propagate": False},
        "wallet": {"level": "INFO", "handlers": ["console"], "propagate": False},
        "billing": {"level": "INFO", "handlers": ["console"], "propagate": False},
        "ops.alerts": {"level": "INFO", "handlers": ["console"], "propagate": False},
    },
    "root": {
        "handlers": ["console"],
        "level": "INFO" if not DEBUG else "DEBUG",
    },
}


# --------------------------------------------------------------------------- alerts
EMAIL_BACKEND = os.environ.get(
    "EMAIL_BACKEND", "django.core.mail.backends.console.EmailBackend")
EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "True").lower() in ("1", "true")
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", "TRADΞOS <alerts@tradeos.local>")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_BOT_USERNAME = os.environ.get("TELEGRAM_BOT_USERNAME", "")
TELEGRAM_WEBHOOK_SECRET = os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")

# Public URL of the API, used to build webhook URLs (e.g. https://tradeos.ndb.de5.net).
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "")
# Only accept TradingView webhooks from TradingView's published IPs (needs the
# real client IP; see bots/webhooks.py).
TRADINGVIEW_ENFORCE_IPS = os.environ.get("TRADINGVIEW_ENFORCE_IPS", "False").lower() in (
    "1", "true",
)

# Luno vs Binance premium: assumed fees + withdrawal costs for a round trip, in %.
PREMIUM_ROUND_TRIP_COST_PCT = os.environ.get("PREMIUM_ROUND_TRIP_COST_PCT", "1.0")

# Firebase Cloud Messaging: service-account JSON (inline or a file path).
FCM_SERVICE_ACCOUNT_JSON = os.environ.get("FCM_SERVICE_ACCOUNT_JSON", "")
