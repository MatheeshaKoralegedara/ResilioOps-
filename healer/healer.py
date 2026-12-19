"""Decides what to do about an alert and does it, within safety limits.

Kept free of Flask and of the Kubernetes client so it can be tested with fakes.
"""

import threading
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime

RESTART = "restart_deployment"
DELETE_POD = "delete_pod"
REPORT = "report"


@dataclass
class Plan:
    action: str
    namespace: str
    name: str
    reason: str


@dataclass
class Settings:
    allowed_namespaces: set[str] = field(default_factory=lambda: {"resilioops"})
    cooldown_seconds: int = 300
    max_actions_per_hour: int = 6
    dry_run: bool = False


def plan_for(alert):
    """Map an Alertmanager alert to a Plan, or None if the healer ignores it."""
    labels = alert.get("labels", {})
    name = labels.get("alertname", "")
    namespace = labels.get("namespace", "resilioops")

    if name == "BackendDown":
        return Plan(RESTART, "resilioops", "backend", "no backend pod is reachable")
    if name == "DeploymentUnavailable" and labels.get("deployment"):
        return Plan(RESTART, namespace, labels["deployment"], "deployment has no ready pods")
    if name == "HighMemoryUsage" and labels.get("pod"):
        deployment = deployment_of(labels["pod"])
        if deployment:
            return Plan(RESTART, namespace, deployment, "a pod is close to its memory limit")
    if name == "BackendPodDown" and labels.get("pod"):
        return Plan(DELETE_POD, namespace, labels["pod"], "pod is unreachable")
    if name == "KubePodCrashLooping" and labels.get("pod"):
        return Plan(REPORT, namespace, labels["pod"], "pod keeps crashing")
    return None


def deployment_of(pod_name):
    """backend-5544d5c84f-7fpbw -> backend (Deployment pods end in two hash parts)."""
    parts = pod_name.split("-")
    return "-".join(parts[:-2]) if len(parts) > 2 else None


class Healer:
    def __init__(self, kube, notify, settings=None, clock=time.monotonic):
        self.kube = kube
        self.notify = notify
        self.settings = settings or Settings()
        self.clock = clock
        self.history = deque(maxlen=100)
        self._last_action = {}
        self._recent_actions = deque()
        self._lock = threading.Lock()

    def handle(self, alert):
        """Handle one alert. Returns the result record, or None if ignored."""
        if alert.get("status") != "firing":
            return None
        plan = plan_for(alert)
        if plan is None:
            return None
        alertname = alert["labels"]["alertname"]

        with self._lock:
            result, detail = self._decide_and_act(plan)

        record = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "alert": alertname,
            "action": plan.action,
            "target": f"{plan.namespace}/{plan.name}",
            "result": result,
            "detail": detail,
        }
        self.history.appendleft(record)
        self.notify(record)
        return record

    def _decide_and_act(self, plan):
        s = self.settings
        if plan.namespace not in s.allowed_namespaces:
            return "skipped", f"namespace {plan.namespace} is not managed by the healer"

        if plan.action == REPORT:
            return "reported", self.kube.diagnose_pod(plan.namespace, plan.name)

        key = (plan.action, plan.namespace, plan.name)
        now = self.clock()
        last = self._last_action.get(key)
        if last is not None and now - last < s.cooldown_seconds:
            wait = int(s.cooldown_seconds - (now - last))
            return "skipped", f"cooldown: acted on this target recently, next try in {wait}s"

        while self._recent_actions and now - self._recent_actions[0] > 3600:
            self._recent_actions.popleft()
        if len(self._recent_actions) >= s.max_actions_per_hour:
            return "skipped", f"limit of {s.max_actions_per_hour} actions per hour reached"

        safe, why = self._is_safe(plan)
        if not safe:
            return "skipped", why

        if s.dry_run:
            return "dry-run", f"would {plan.action.replace('_', ' ')} ({plan.reason})"

        try:
            if plan.action == RESTART:
                self.kube.restart_deployment(plan.namespace, plan.name)
            else:
                self.kube.delete_pod(plan.namespace, plan.name)
        except Exception as exc:  # report every failure instead of crashing
            return "failed", str(exc)

        self._last_action[key] = now
        self._recent_actions.append(now)
        return "done", plan.reason

    def _is_safe(self, plan):
        if plan.action == RESTART:
            desired, updated = self.kube.deployment_status(plan.namespace, plan.name)
            if desired == 0:
                return False, "deployment is scaled to 0 on purpose"
            if updated < desired:
                return False, "a rollout is in progress; a restart would not help"
            return True, ""
        ready = self.kube.pod_ready(plan.namespace, plan.name)
        if ready is None:
            return False, "pod no longer exists"
        if ready:
            return False, "pod is ready again; nothing to fix"
        return True, ""
