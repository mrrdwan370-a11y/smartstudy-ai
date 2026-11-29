import os
from pathlib import Path
from urllib.parse import urlparse

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_env():
    for name in (".env", ".env.pa"):
        p = BASE_DIR / name
        if p.exists():
            for line in p.read_text().splitlines():
                line = line.split("#", 1)[0].strip() if not line.strip().startswith("SECRET") else line.strip()
                if "=" in line:
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()
env = os.environ.get

SECRET_KEY = env("SECRET_KEY", "dev-insecure-change-me")
DEBUG = env("DEBUG", "0") == "1"
ALLOWED_HOSTS = [h for h in env("ALLOWED_HOSTS", "*").split(",") if h]
PUBLIC_BASE_URL = env("PUBLIC_BASE_URL", "http://localhost:8000")
CSRF_TRUSTED_ORIGINS = [o for o in env("CSRF_TRUSTED_ORIGINS", PUBLIC_BASE_URL).split(",") if o]
DEPLOYMENT_MODE = env("DEPLOYMENT_MODE", "full-stack")  # full-stack | demo-hosted

INSTALLED_APPS = [
    "django.contrib.admin", "django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions",
    "django.contrib.messages", "django.contrib.staticfiles",
    "rest_framework",
    "apps.accounts", "apps.learning", "apps.ai", "apps.billing", "apps.web", "apps.api",
]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.web.i18n.LocaleMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [{
    "BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [], "APP_DIRS": True,
    "OPTIONS": {"context_processors": [
        "django.template.context_processors.request", "django.contrib.auth.context_processors.auth",
        "django.contrib.messages.context_processors.messages", "apps.web.context.common"]},
}]

_db = env("DATABASE_URL", "")
if _db.startswith("postgres"):
    u = urlparse(_db)
    DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql", "NAME": u.path.lstrip("/"), "USER": u.username,
                             "PASSWORD": u.password, "HOST": u.hostname, "PORT": u.port or 5432, "CONN_MAX_AGE": 60}}
else:
    DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": env("SQLITE_PATH", str(BASE_DIR / "db.sqlite3"))}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
AUTH_USER_MODEL = "accounts.User"
AUTH_PASSWORD_VALIDATORS = [{"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 8}},
                            {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"}]
PASSWORD_HASHERS = ["django.contrib.auth.hashers.PBKDF2PasswordHasher"]
LOGIN_URL = "/login/"
LOGIN_REDIRECT_URL = "/app/"
LANGUAGE_CODE = "en"
TIME_ZONE = env("TIME_ZONE", "UTC")
USE_I18N = False
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "/media/"
MEDIA_ROOT = Path(env("MEDIA_ROOT", str(BASE_DIR / "media")))

_redis = env("REDIS_URL", "")
if _redis:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": _redis}}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "cache_table"}}
CELERY_BROKER_URL = _redis
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = not DEBUG and PUBLIC_BASE_URL.startswith("https")
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
SECURE_CONTENT_TYPE_NOSNIFF = True
X_FRAME_OPTIONS = "DENY"
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
MAX_UPLOAD_BYTES = int(env("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))
ALLOWED_UPLOAD_EXT = ("pdf", "txt", "md")

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.UserRateThrottle", "rest_framework.throttling.AnonRateThrottle"],
    "DEFAULT_THROTTLE_RATES": {"user": "600/hour", "anon": "60/hour"},
    "DEFAULT_PAGINATION_CLASS": "rest_framework.pagination.PageNumberPagination", "PAGE_SIZE": 50,
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
}

# Email (verification / reset). Without EMAIL_HOST nothing is delivered: links are logged and shown honestly in the UI.
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend" if EMAIL_HOST else "django.core.mail.backends.console.EmailBackend"
EMAIL_PORT = int(env("EMAIL_PORT", "587"))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env("EMAIL_USE_TLS", "1") == "1"
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "Smart Study AI <noreply@smartstudy.local>")
EMAIL_CONFIGURED = bool(EMAIL_HOST)

GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", "")
GOOGLE_CLIENT_SECRET = env("GOOGLE_CLIENT_SECRET", "")

# AI (OpenAI-compatible provider; several models separated by commas = fallback chain)
AI_PROVIDER = env("AI_PROVIDER", "auto")  # auto | openai_compatible | ollama | offline
AI_BASE_URL = env("AI_BASE_URL", "https://openrouter.ai/api/v1")
AI_API_KEY = env("AI_API_KEY", "")
AI_MODEL = env("AI_MODEL", "google/gemma-4-31b-it:free,google/gemma-4-26b-a4b-it:free,nvidia/nemotron-3-ultra-550b-a55b:free")
AI_TIMEOUT = int(env("AI_TIMEOUT", "40"))
OLLAMA_URL = env("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = env("OLLAMA_MODEL", "llama3.1")
AI_COST_PER_1K = {"prompt": float(env("AI_COST_PROMPT_PER_1K", "0")), "completion": float(env("AI_COST_COMPLETION_PER_1K", "0"))}

# Payments: configurable provider. Nothing is ever marked paid except by a verified provider webhook.
PAYMENT_PROVIDER = env("PAYMENT_PROVIDER", "")  # "" (not configured) | stripe
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", "")
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", "")
STRIPE_PRICE_PRO = env("STRIPE_PRICE_PRO", "")
STRIPE_PRICE_INSTITUTION = env("STRIPE_PRICE_INSTITUTION", "")

# Transparent, configurable mastery algorithm (see docs/ADAPTIVE_ENGINE.md)
MASTERY = {
    "prior": 0.35,            # starting belief before evidence
    "prior_weight": 2.0,      # pseudo-observations backing the prior
    "difficulty_weight": {1: 0.8, 2: 1.0, 3: 1.35},
    "evidence_half_life_days": 21.0,   # older answers count less
    "base_stability_days": 3.0,        # retention half-life before reinforcement
    "stability_growth": 1.8,           # stability multiplier per consecutive success
    "fast_seconds": {1: 15, 2: 30, 3: 60},
    "speed_bonus": 0.08,
    "strong": 0.75, "weak": 0.5, "forgotten_retention": 0.55,
}
LOGGING = {"version": 1, "disable_existing_loggers": False,
           "handlers": {"console": {"class": "logging.StreamHandler"}},
           "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")}}
