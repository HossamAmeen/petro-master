"""Test settings on PostgreSQL, for the race-condition tests (``-m race``).

SQLite ignores ``SELECT ... FOR UPDATE`` and serializes every write, so
locking can only be checked against a real PostgreSQL. ``make test-race``
starts a throwaway container and points these settings at it; override the
connection with the RACE_DB_* environment variables.
"""

import os

from config.settings_test import *  # noqa: F401, F403

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.environ.get("RACE_DB_NAME", "petromaster_race"),
        "USER": os.environ.get("RACE_DB_USER", "postgres"),
        "PASSWORD": os.environ.get("RACE_DB_PASSWORD", "postgres"),
        "HOST": os.environ.get("RACE_DB_HOST", "127.0.0.1"),
        "PORT": os.environ.get("RACE_DB_PORT", "55432"),
    }
}
