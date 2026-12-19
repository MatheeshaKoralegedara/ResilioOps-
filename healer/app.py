import json
import logging
import os
import urllib.request

from flask import Flask, Response, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, Counter, generate_latest

from healer import Healer, Settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("healer")

ACTIONS = Counter("healer_actions_total", "Healer decisions", ["alert", "action", "result"])
ICONS = {"done": "🛠️", "dry-run": "🧪", "reported": "🔎", "skipped": "⏸️", "failed": "❌"}
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "")


def notify(record):
    ACTIONS.labels(record["alert"], record["action"], record["result"]).inc()
    log.info(json.dumps(record))
    if not DISCORD_WEBHOOK_URL:
        return
    text = (
        f"{ICONS.get(record['result'], '')} **Auto-healer: {record['result']}**\n"
        f"**Alert:** {record['alert']}\n"
        f"**Action:** {record['action'].replace('_', ' ')} `{record['target']}`\n"
        f"**Detail:** {record['detail']}"
    )[:1900]
    body = json.dumps({"content": text}).encode()
    req = urllib.request.Request(
        DISCORD_WEBHOOK_URL,
        data=body,
        headers={"Content-Type": "application/json", "User-Agent": "resilioops-healer"},
    )
    try:
        urllib.request.urlopen(req, timeout=5).close()
    except Exception as exc:  # Discord being down must not stop the healer
        log.warning("Discord notification failed: %s", exc)


def settings_from_env():
    return Settings(
        allowed_namespaces=set(os.getenv("ALLOWED_NAMESPACES", "resilioops").split(",")),
        cooldown_seconds=int(os.getenv("COOLDOWN_SECONDS", "300")),
        max_actions_per_hour=int(os.getenv("MAX_ACTIONS_PER_HOUR", "6")),
        dry_run=os.getenv("DRY_RUN", "false").lower() == "true",
    )


def create_app(healer):
    app = Flask(__name__)

    @app.post("/alerts")
    def alerts():
        payload = request.get_json(silent=True) or {}
        results = [r for a in payload.get("alerts", []) if (r := healer.handle(a))]
        return jsonify({"handled": len(results), "results": results})

    @app.get("/actions")
    def actions():
        return jsonify(list(healer.history))

    @app.get("/healthz")
    def healthz():
        return jsonify({"status": "ok", "dry_run": healer.settings.dry_run})

    @app.get("/metrics")
    def metrics():
        return Response(generate_latest(), mimetype=CONTENT_TYPE_LATEST)

    return app


def build_app():
    from kube import KubeOps

    return create_app(Healer(KubeOps(), notify, settings_from_env()))
