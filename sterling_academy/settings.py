import os
import sys
from datetime import timedelta
from pathlib import Path

import dj_database_url
from dotenv import load_dotenv

from django.core.exceptions import ImproperlyConfigured


# --------------------------------------------------
# BASE DIRECTORY AND ENVIRONMENT
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent.parent

load_dotenv(BASE_DIR / ".env")


# --------------------------------------------------
# SECURITY SETTINGS
# --------------------------------------------------

DEBUG = os.environ.get("DJANGO_DEBUG", "False").lower() == "true"

SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY")

if not SECRET_KEY:
    if DEBUG:
        SECRET_KEY = "django-insecure-local-development-only-key"
    else:
        raise ImproperlyConfigured(
            "DJANGO_SECRET_KEY must be configured."
        )

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get(
        "DJANGO_ALLOWED_HOSTS",
        "localhost,127.0.0.1"
    ).split(",")
    if host.strip()
]

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.environ.get(
        "DJANGO_CSRF_TRUSTED_ORIGINS", ""
    ).split(",")
    if origin.strip()
]


# Django admin location. Set DJANGO_ADMIN_URL on Render to something private,
# e.g. "sterling-ops-7f3k/", so the admin login is not at the well-known /admin/.
ADMIN_URL = os.environ.get("DJANGO_ADMIN_URL", "admin/").strip("/") + "/"

# Public self-registration is OFF by default: the Director creates accounts
# from User Accounts. Set ALLOW_SELF_REGISTRATION=True to let employees sign
# themselves up (they can only ever become plain Employees, never Directors).
ALLOW_SELF_REGISTRATION = (
    os.environ.get("ALLOW_SELF_REGISTRATION", "False").lower() == "true"
)


# --------------------------------------------------
# APPLICATIONS
# --------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    "core",
    "accounts",
    "employees",
    "leave",
    "attendance",
    "training",
    "claims",
    "finance",

    # Login lockout / brute-force protection
    "axes",
]


# --------------------------------------------------
# CUSTOM USER MODEL
# --------------------------------------------------

AUTH_USER_MODEL = "accounts.User"


# --------------------------------------------------
# MIDDLEWARE
# --------------------------------------------------

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    # WhiteNoise serves /static/ files when DEBUG=False (Render).
    # Must sit directly after SecurityMiddleware.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    # Order matters: prove identity (2FA) before anything else is reachable.
    "accounts.middleware.TwoFactorMiddleware",
    # Sends users with a temporary password to the change-password page.
    "accounts.middleware.ForcePasswordChangeMiddleware",
    "accounts.middleware.EmailVerificationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    # Must be last: returns the lockout response after too many failed logins.
    "axes.middleware.AxesMiddleware",
]

# On a developer PC (DEBUG on) let Django serve /static/ straight from the
# project's static folders. Otherwise WhiteNoise would serve an old generated
# copy from `staticfiles/` and CSS or JS edits would seem to do nothing.
# Only for `manage.py runserver`: gunicorn on Render keeps WhiteNoise either way.
if DEBUG and "runserver" in sys.argv:
    MIDDLEWARE.remove("whitenoise.middleware.WhiteNoiseMiddleware")


# --------------------------------------------------
# URL AND WSGI CONFIGURATION
# --------------------------------------------------

ROOT_URLCONF = "sterling_academy.urls"

WSGI_APPLICATION = "sterling_academy.wsgi.application"


# --------------------------------------------------
# TEMPLATES
# --------------------------------------------------

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "core.context_processors.academy_context",
            ],
        },
    },
]


# --------------------------------------------------
# DATABASE - NEON POSTGRESQL
# --------------------------------------------------

DATABASE_URL = os.environ.get("DATABASE_URL")

if DATABASE_URL:
    DATABASES = {
        "default": dj_database_url.parse(
            DATABASE_URL,
            conn_max_age=0,
            ssl_require=True,
        )
    }

    DATABASES["default"]["DISABLE_SERVER_SIDE_CURSORS"] = True

elif DEBUG:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": BASE_DIR / "db.sqlite3",
        }
    }

else:
    raise ImproperlyConfigured(
        "DATABASE_URL must be configured for production."
    )


# --------------------------------------------------
# AUTHENTICATION BACKENDS, PASSWORD HASHING, LOGIN LOCKOUT
# --------------------------------------------------

AUTHENTICATION_BACKENDS = [
    # Axes must be first so locked-out users are rejected before any password check.
    "axes.backends.AxesStandaloneBackend",
    # Email OR phone login.
    "accounts.backends.EmailOrPhoneBackend",
]

# Argon2 for new passwords. PBKDF2 stays listed so existing hashes keep
# working and are upgraded to Argon2 automatically at the user's next login.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher",
]

# Number of trusted reverse proxies in front of Django that append to
# X-Forwarded-For. Used for login history, audit log and lockout.
# If the IPs shown in Login History look like proxy addresses, raise this.
TRUSTED_PROXY_COUNT = int(os.environ.get("TRUSTED_PROXY_COUNT", "1"))

AXES_FAILURE_LIMIT = int(os.environ.get("AXES_FAILURE_LIMIT", "5"))
AXES_COOLOFF_TIME = timedelta(minutes=int(os.environ.get("AXES_COOLOFF_MINUTES", "15")))
# Lock a specific account + IP combination (an outsider cannot lock out
# a real user from their own network by guessing at it from elsewhere).
AXES_LOCKOUT_PARAMETERS = [["ip_address", "username"]]
AXES_RESET_ON_SUCCESS = True
AXES_CLIENT_IP_CALLABLE = "accounts.services.get_client_ip"
AXES_USERNAME_CALLABLE = "accounts.services.get_login_identifier"
AXES_LOCKOUT_TEMPLATE = "accounts/locked_out.html"
AXES_ENABLED = os.environ.get("AXES_ENABLED", "True").lower() == "true"


# --------------------------------------------------
# PASSWORD VALIDATION
# --------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


# --------------------------------------------------
# INTERNATIONALIZATION
# --------------------------------------------------

LANGUAGE_CODE = "en-us"

TIME_ZONE = "Asia/Kolkata"

USE_I18N = True

USE_TZ = True


# --------------------------------------------------
# STATIC AND MEDIA FILES
# --------------------------------------------------
# Expected layout in the repo:
#   static/css/sterling-v2.css
#   static/img/logo.png
#   static/img/favicon.png
# (or the same paths inside an app's own static/ folder)
#
# `python manage.py collectstatic` copies everything into STATIC_ROOT,
# and WhiteNoise serves it from there.

STATIC_URL = "/static/"

STATIC_ROOT = BASE_DIR / "staticfiles"

STATICFILES_DIRS = [
    BASE_DIR / "static",
] if (BASE_DIR / "static").exists() else []

# Django 4.2+ style. CompressedStaticFilesStorage (not the Manifest variant)
# so a missing file never crashes a page render with a 500.
# Uploads live in the database (survive Render restarts and deploys, and are
# covered by database backups). Set FILE_STORAGE=disk only for local experiments.
_DEFAULT_FILE_BACKEND = (
    "django.core.files.storage.FileSystemStorage"
    if os.environ.get("FILE_STORAGE", "database").lower() == "disk"
    else "core.storage.DatabaseStorage"
)

STORAGES = {
    "default": {
        "BACKEND": _DEFAULT_FILE_BACKEND,
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedStaticFilesStorage",
    },
}

MEDIA_URL = "/media/"

MEDIA_ROOT = BASE_DIR / "media"


# --------------------------------------------------
# DEFAULT PRIMARY KEY
# --------------------------------------------------

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# --------------------------------------------------
# EMAIL CONFIGURATION
# --------------------------------------------------

# Render's free plan blocks SMTP, so real email goes through Brevo's web API.
# Set BREVO_API_KEY on Render to turn it on. Without it, emails are only
# printed to the log (fine for local development).
BREVO_API_KEY = os.environ.get("BREVO_API_KEY", "")

if BREVO_API_KEY:
    INSTALLED_APPS.append("anymail")
    ANYMAIL = {
        "BREVO_API_KEY": BREVO_API_KEY,
        # (connect, read) seconds. Keep well under gunicorn's 30s worker timeout.
        "REQUESTS_TIMEOUT": (5, int(os.environ.get("EMAIL_TIMEOUT", "10"))),
    }
    EMAIL_BACKEND = "anymail.backends.brevo.EmailBackend"
else:
    EMAIL_BACKEND = os.environ.get(
        "DJANGO_EMAIL_BACKEND",
        "django.core.mail.backends.console.EmailBackend"
    )

# Never let a slow mail server hang a web request.
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "10"))

EMAIL_HOST = os.environ.get("EMAIL_HOST", "")
EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))

EMAIL_USE_TLS = os.environ.get(
    "EMAIL_USE_TLS", "True"
).lower() == "true"

EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")

DEFAULT_FROM_EMAIL = os.environ.get(
    "DEFAULT_FROM_EMAIL",
    "Sterling AI Academy <noreply@sterlingai.in>"
)

# --------------------------------------------------
# ERROR ALERTS
# --------------------------------------------------
# Set ERROR_ALERT_EMAILS (comma separated) on Render to get an email whenever
# the site hits a server error. At most 10 per hour, and no request data is
# included. With nothing set, nothing is sent.
ERROR_ALERT_EMAILS = [
    e.strip() for e in os.environ.get("ERROR_ALERT_EMAILS", "").split(",") if e.strip()
]
ADMINS = [("Sterling Admin", e) for e in ERROR_ALERT_EMAILS]
SERVER_EMAIL = DEFAULT_FROM_EMAIL
EMAIL_SUBJECT_PREFIX = "[Sterling AI Academy] "

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "throttle": {"()": "core.logging_utils.ThrottleFilter", "limit": 10, "window": 3600},
    },
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
        "alert": {
            "class": "core.logging_utils.SafeAdminEmailHandler",
            "level": "ERROR",
            "filters": ["throttle"],
        },
    },
    "root": {"handlers": ["console"], "level": "WARNING"},
    "loggers": {
        "django.request": {"handlers": ["console", "alert"], "level": "ERROR", "propagate": False},
    },
}


# --------------------------------------------------
# VERIFICATION AND TWO-FACTOR POLICY
# --------------------------------------------------
# Turn REQUIRE_EMAIL_VERIFICATION on only AFTER BREVO_API_KEY works, or
# nobody will be able to receive a code. The Django admin stays reachable.
REQUIRE_EMAIL_VERIFICATION = (
    os.environ.get("REQUIRE_EMAIL_VERIFICATION", "False").lower() == "true"
)
# Force every Director to enrol an authenticator app at next sign-in.
REQUIRE_DIRECTOR_2FA = (
    os.environ.get("REQUIRE_DIRECTOR_2FA", "False").lower() == "true"
)
# Key used to encrypt stored 2FA secrets. If unset it is derived from
# DJANGO_SECRET_KEY (so rotating that key would invalidate all 2FA setups).
# Generate one with:
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
FIELD_ENCRYPTION_KEY = os.environ.get("FIELD_ENCRYPTION_KEY", "")


# --------------------------------------------------
# SECURITY HEADERS
# --------------------------------------------------

# Render terminates HTTPS at its proxy and forwards plain HTTP to Django.
# This header tells Django the original request was HTTPS, so
# SECURE_SSL_REDIRECT and secure cookies don't cause redirect loops.
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

SECURE_SSL_REDIRECT = (
    os.environ.get("SECURE_SSL_REDIRECT", "False").lower() == "true"
)

SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG

# Idle timeout: users are signed out after this many seconds without activity.
SESSION_COOKIE_AGE = int(os.environ.get("SESSION_IDLE_SECONDS", "7200"))
SESSION_SAVE_EVERY_REQUEST = True

# HSTS tells browsers to use HTTPS only. Subdomains are deliberately NOT
# included because sterlingai.in hosts other sites.
SECURE_HSTS_SECONDS = 0 if DEBUG else int(os.environ.get("SECURE_HSTS_SECONDS", "2592000"))
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False

X_FRAME_OPTIONS = "DENY"