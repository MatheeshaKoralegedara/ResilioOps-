import psycopg
import redis

import app as backend


def visitor_count(response):
    return int(response.get_json()["message"].split(": ")[1])


def test_healthz(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.get_json() == {"status": "ok"}


def test_ready_when_everything_is_up(client):
    response = client.get("/ready")
    assert response.status_code == 200
    assert response.get_json()["checks"] == {"postgres": "ok", "redis": "ok"}


def test_home_reads_postgres_then_cache(client):
    first = client.get("/")
    second = client.get("/")

    assert first.status_code == 200
    assert first.get_json()["source"] == "postgresql"
    assert second.get_json()["source"] == "redis-cache"
    assert second.get_json()["message"] == first.get_json()["message"]


def test_cache_entry_expires(client):
    client.get("/")
    ttl = backend.cache.client.ttl(backend.CACHE_KEY)
    assert 0 < ttl <= backend.CACHE_TTL_SECONDS


def test_each_uncached_visit_is_counted(client):
    first = visitor_count(client.get("/"))
    backend.cache.client.delete(backend.CACHE_KEY)
    second = visitor_count(client.get("/"))
    assert second == first + 1


def test_home_works_without_redis(client, monkeypatch):
    broken = redis.Redis(host="localhost", port=1, socket_connect_timeout=1)
    monkeypatch.setattr(backend.cache, "client", broken)

    response = client.get("/")

    assert response.status_code == 200
    assert response.get_json()["source"] == "postgresql"
    assert backend.cache.available is False


def test_ready_without_redis_stays_ready(client, monkeypatch):
    broken = redis.Redis(host="localhost", port=1, socket_connect_timeout=1)
    monkeypatch.setattr(backend.cache, "client", broken)
    client.get("/")  # the failed cache call marks Redis unavailable

    response = client.get("/ready")

    assert response.status_code == 200
    assert response.get_json()["checks"]["redis"] == "unavailable"


def raise_database_down(*args, **kwargs):
    raise psycopg.OperationalError("database down")


def test_home_returns_503_without_postgres(client, monkeypatch):
    monkeypatch.setattr(backend.db_pool, "connection", raise_database_down)

    response = client.get("/")

    assert response.status_code == 503
    assert response.get_json() == {"error": "database unavailable"}


def test_not_ready_without_postgres(client, monkeypatch):
    monkeypatch.setattr(backend.db_pool, "connection", raise_database_down)

    response = client.get("/ready")

    assert response.status_code == 503
    assert response.get_json()["checks"]["postgres"] == "unavailable"


def test_healthz_does_not_need_postgres(client, monkeypatch):
    monkeypatch.setattr(backend.db_pool, "connection", raise_database_down)
    assert client.get("/healthz").status_code == 200


def test_metrics_endpoint(client):
    client.get("/")
    body = client.get("/metrics").get_data(as_text=True)
    assert "flask_http_request_total" in body
