"""
Test configuration for external search tests.

These tests are pure unit tests that mock all external dependencies.
They do not require a database or any external services.
"""

import pytest

# Disable the database fixtures from the parent conftest
pytestmark = pytest.mark.skip_parent_conftest

# Override the autouse fixtures to do nothing
@pytest.fixture(autouse=True)
def _skip_db_setup():
    """Skip database setup for external search tests."""
    yield

@pytest.fixture(autouse=True)
def _skip_redis():
    """Skip redis setup for external search tests."""
    yield