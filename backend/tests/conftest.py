import os

# Defaults match the CI service containers. Override with environment variables
# to run against another database or cache.
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("REDIS_HOST", "localhost")
os.environ.setdefault("POSTGRES_DB", "resilioops_test")
os.environ.setdefault("POSTGRES_USER", "postgres")
os.environ.setdefault("POSTGRES_PASSWORD", "postgres")

import pytest

import app as backend


@pytest.fixture(scope="session", autouse=True)
def database_ready():
    backend.db_pool.wait(timeout=30)


@pytest.fixture
def client():
    return backend.app.test_client()


@pytest.fixture(autouse=True)
def clean_cache():
    """Each test starts with an empty, working cache."""
    backend.cache._skip_until = 0.0
    backend.cache.client.delete(backend.CACHE_KEY)
    yield
    backend.cache._skip_until = 0.0
