"""
Test settings for running pytest.

Key differences from local:
- DEBUG = False (like production)
- Faster password hasher
- No OIDC warnings
"""

from .base import *  # noqa: F403

# GENERAL
# ----------------------------------------------------------------------------------------------------------------------
DEBUG = False
SECRET_KEY = "test-secret-key-not-for-production"  # noqa: S105
ALLOWED_HOSTS = ["localhost", "testserver"]

# Disable OIDC for tests
OIDC_CLIENT_ID = None
OIDC_CLIENT_SECRET = None
OIDC_DISCOVERY_URL = None

# Tests rely on clear_data / load_base_data; keep them enabled by default.
ENABLE_DESTRUCTIVE_STAFF_ACTIONS = True

# EXTERNAL SERVICES
# ----------------------------------------------------------------------------------------------------------------------
# The container's .env carries the real tokens, and base.py reads them from the environment:
# a test that simulates a failing mail then posted to the real ops channel. Tests that need
# Mattermost or OTYS set fake values with override_settings.
MATTERMOST_TOKEN = ""
MATTERMOST_WIES_OPS_CHANNEL_URL = ""
OTYS_API_KEY = ""
OTYS_URL = ""

# PASSWORDS
# ----------------------------------------------------------------------------------------------------------------------
# Use fast password hasher for tests
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

# CACHES
# ----------------------------------------------------------------------------------------------------------------------
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
    },
}

# EMAIL
# ----------------------------------------------------------------------------------------------------------------------
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"

# LOGGING
# ----------------------------------------------------------------------------------------------------------------------
# Reduce logging noise during tests
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    "root": {
        "handlers": ["console"],
        "level": "WARNING",
    },
}
