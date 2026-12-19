import logging
import os
import threading
import time

import psycopg
import redis
from flask import Flask, jsonify
from prometheus_flask_exporter import PrometheusMetrics
from psycopg_pool import ConnectionPool
from redis.backoff import NoBackoff
from redis.retry import Retry

CACHE_KEY = "homepage"
CACHE_TTL_SECONDS = int(os.getenv("CACHE_TTL_SECONDS", "30"))
# After a Redis error, skip the cache for this long instead of waiting on it.
REDIS_COOLDOWN_SECONDS = 10
# Arbitrary id: stops replicas racing each other to create the table.
SCHEMA_LOCK_ID = 7301

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("resilioops")

app = Flask(__name__)
metrics = PrometheusMetrics(app)


def prepare_connection(conn):
    """Make sure the schema exists on every new database connection."""
    conn.execute("SELECT pg_advisory_xact_lock(%s)", (SCHEMA_LOCK_ID,))
    conn.execute("CREATE TABLE IF NOT EXISTS visitors (id SERIAL PRIMARY KEY, message TEXT)")
    conn.commit()


# The pool connects in the background, so the app starts even if PostgreSQL is
# down, and it replaces broken connections once PostgreSQL is back.
db_pool = ConnectionPool(
    kwargs={
        "host": os.getenv("DB_HOST", "postgres"),
        "port": int(os.getenv("DB_PORT", "5432")),
        "dbname": os.environ["POSTGRES_DB"],
        "user": os.environ["POSTGRES_USER"],
        "password": os.environ["POSTGRES_PASSWORD"],
        "connect_timeout": 3,
    },
    min_size=1,
    max_size=5,
    timeout=3,
    reconnect_timeout=10,
    configure=prepare_connection,
    check=ConnectionPool.check_connection,
    open=True,
)


class Cache:
    """Redis is optional: on any error the app carries on without it."""

    def __init__(self):
        self.client = redis.Redis(
            host=os.getenv("REDIS_HOST", "redis"),
            port=int(os.getenv("REDIS_PORT", "6379")),
            decode_responses=True,
            socket_connect_timeout=1,
            socket_timeout=1,
            retry=Retry(NoBackoff(), 0),  # the default retries add 10+ seconds
        )
        self._skip_until = 0.0
        self._lock = threading.Lock()

    @property
    def available(self):
        return time.monotonic() >= self._skip_until

    def _call(self, action, *args, **kwargs):
        if not self.available:
            return None
        try:
            return getattr(self.client, action)(*args, **kwargs)
        except redis.RedisError as exc:
            with self._lock:
                self._skip_until = time.monotonic() + REDIS_COOLDOWN_SECONDS
            log.warning(
                "Redis %s failed, skipping cache for %ss: %s", action, REDIS_COOLDOWN_SECONDS, exc
            )
            return None

    def get(self, key):
        return self._call("get", key)

    def set(self, key, value):
        self._call("set", key, value, ex=CACHE_TTL_SECONDS)


cache = Cache()


@app.errorhandler(psycopg.OperationalError)
def database_unavailable(exc):
    log.error("Database unavailable: %s", exc)
    return jsonify({"error": "database unavailable"}), 503


@app.route("/")
def home():
    cached = cache.get(CACHE_KEY)
    if cached:
        return jsonify({"source": "redis-cache", "message": cached})

    with db_pool.connection() as conn:
        conn.execute("INSERT INTO visitors (message) VALUES ('ResilioOps Visitor Connected')")
        count = conn.execute("SELECT COUNT(*) FROM visitors").fetchone()[0]

    message = f"Visitor count: {count}"
    cache.set(CACHE_KEY, message)
    return jsonify({"source": "postgresql", "message": message})


@app.route("/healthz")
@metrics.do_not_track()
def healthz():
    """Liveness: the process responds. Must not depend on other services."""
    return jsonify({"status": "ok"})


@app.route("/ready")
@metrics.do_not_track()
def ready():
    """Readiness: only PostgreSQL is required. Redis is reported, never checked
    here, so a Redis outage cannot take the backend out of service."""
    checks = {
        "postgres": "ok",
        "redis": "ok" if cache.available else "unavailable",
    }
    try:
        with db_pool.connection(timeout=2) as conn:
            conn.execute("SELECT 1")
    except psycopg.OperationalError:
        checks["postgres"] = "unavailable"
        return jsonify({"status": "not ready", "checks": checks}), 503

    return jsonify({"status": "ready", "checks": checks})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
