from unittest.mock import patch

import pytest
from django.conf import settings


def pytest_collection_modifyitems(config, items):
    """Race tests need real row locks, which SQLite does not have."""
    if "postgresql" in settings.DATABASES["default"]["ENGINE"]:
        return
    skip = pytest.mark.skip(reason="race tests run on PostgreSQL: make test-race")
    for item in items:
        if "race" in item.keywords:
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def mock_sms():
    """Cash-request OTPs go out by SMS; never reach the provider."""
    with patch("apps.notifications.tasks.send_sms") as send_sms:
        yield send_sms
