import pytest

from app import create_app
from healer import DELETE_POD, REPORT, RESTART, Healer, Settings, plan_for


class FakeKube:
    def __init__(self):
        self.deployments = {("resilioops", "backend"): (2, 2), ("resilioops", "redis"): (1, 1)}
        self.pods = {("resilioops", "backend-abc12-xyz34"): False}
        self.calls = []
        self.fail = False

    def deployment_status(self, namespace, name):
        return self.deployments[(namespace, name)]

    def restart_deployment(self, namespace, name):
        if self.fail:
            raise RuntimeError("API unavailable")
        self.calls.append((RESTART, namespace, name))

    def pod_ready(self, namespace, name):
        return self.pods.get((namespace, name))

    def delete_pod(self, namespace, name):
        self.calls.append((DELETE_POD, namespace, name))

    def diagnose_pod(self, namespace, name):
        return f"diagnosis of {name}"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def alert(name, status="firing", **labels):
    return {"status": status, "labels": {"alertname": name, **labels}}


@pytest.fixture
def kube():
    return FakeKube()


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def notes():
    return []


@pytest.fixture
def healer(kube, clock, notes):
    return Healer(kube, notes.append, Settings(), clock=clock)


# --- which alert leads to which plan -------------------------------------------


def test_backend_down_restarts_backend():
    plan = plan_for(alert("BackendDown"))
    assert (plan.action, plan.namespace, plan.name) == (RESTART, "resilioops", "backend")


def test_deployment_unavailable_restarts_that_deployment():
    plan = plan_for(alert("DeploymentUnavailable", namespace="resilioops", deployment="redis"))
    assert (plan.action, plan.name) == (RESTART, "redis")


def test_high_memory_restarts_owning_deployment():
    plan = plan_for(
        alert("HighMemoryUsage", namespace="resilioops", pod="backend-5544d5c84f-7fpbw")
    )
    assert (plan.action, plan.name) == (RESTART, "backend")


def test_pod_down_deletes_pod():
    plan = plan_for(alert("BackendPodDown", namespace="resilioops", pod="backend-abc12-xyz34"))
    assert (plan.action, plan.name) == (DELETE_POD, "backend-abc12-xyz34")


def test_crash_loop_is_only_reported():
    plan = plan_for(alert("KubePodCrashLooping", namespace="resilioops", pod="backend-a-b"))
    assert plan.action == REPORT


def test_unknown_alerts_are_ignored(healer, kube):
    assert healer.handle(alert("Watchdog")) is None
    assert kube.calls == []


def test_resolved_alerts_are_ignored(healer, kube):
    assert healer.handle(alert("BackendDown", status="resolved")) is None
    assert kube.calls == []


# --- acting and safety limits --------------------------------------------------


def test_acts_and_notifies(healer, kube, notes):
    record = healer.handle(alert("BackendDown"))
    assert record["result"] == "done"
    assert kube.calls == [(RESTART, "resilioops", "backend")]
    assert notes == [record]
    assert healer.history[0] == record


def test_other_namespaces_are_never_touched(healer, kube):
    record = healer.handle(alert("DeploymentUnavailable", namespace="kube-system", deployment="x"))
    assert record["result"] == "skipped"
    assert kube.calls == []


def test_cooldown_blocks_repeat_then_expires(healer, kube, clock):
    healer.handle(alert("BackendDown"))
    clock.now += 60
    assert healer.handle(alert("BackendDown"))["result"] == "skipped"
    clock.now += 300
    assert healer.handle(alert("BackendDown"))["result"] == "done"
    assert len(kube.calls) == 2


def test_hourly_limit(kube, clock, notes):
    healer = Healer(kube, notes.append, Settings(cooldown_seconds=0, max_actions_per_hour=2), clock)
    results = []
    for _ in range(3):
        results.append(healer.handle(alert("BackendDown"))["result"])
        clock.now += 1
    assert results == ["done", "done", "skipped"]
    clock.now += 3600
    assert healer.handle(alert("BackendDown"))["result"] == "done"


def test_scaled_to_zero_is_left_alone(healer, kube):
    kube.deployments[("resilioops", "backend")] = (0, 0)
    record = healer.handle(alert("BackendDown"))
    assert record["result"] == "skipped"
    assert "scaled to 0" in record["detail"]
    assert kube.calls == []


def test_no_restart_during_a_rollout(healer, kube):
    kube.deployments[("resilioops", "backend")] = (2, 1)
    record = healer.handle(alert("BackendDown"))
    assert record["result"] == "skipped"
    assert kube.calls == []


def test_ready_pod_is_not_deleted(healer, kube):
    kube.pods[("resilioops", "backend-abc12-xyz34")] = True
    pod_alert = alert("BackendPodDown", namespace="resilioops", pod="backend-abc12-xyz34")
    assert healer.handle(pod_alert)["result"] == "skipped"
    assert kube.calls == []


def test_unready_pod_is_deleted(healer, kube):
    pod_alert = alert("BackendPodDown", namespace="resilioops", pod="backend-abc12-xyz34")
    assert healer.handle(pod_alert)["result"] == "done"
    assert kube.calls == [(DELETE_POD, "resilioops", "backend-abc12-xyz34")]


def test_dry_run_changes_nothing(kube, clock, notes):
    healer = Healer(kube, notes.append, Settings(dry_run=True), clock)
    assert healer.handle(alert("BackendDown"))["result"] == "dry-run"
    assert kube.calls == []


def test_failure_is_reported_not_raised(healer, kube):
    kube.fail = True
    record = healer.handle(alert("BackendDown"))
    assert record["result"] == "failed"
    assert "API unavailable" in record["detail"]


def test_failed_action_does_not_start_cooldown(healer, kube):
    kube.fail = True
    healer.handle(alert("BackendDown"))
    kube.fail = False
    assert healer.handle(alert("BackendDown"))["result"] == "done"


def test_report_includes_diagnosis(healer):
    crash = alert("KubePodCrashLooping", namespace="resilioops", pod="backend-a-b")
    record = healer.handle(crash)
    assert record["result"] == "reported"
    assert "diagnosis of backend-a-b" in record["detail"]


# --- HTTP interface --------------------------------------------------------------


def test_alertmanager_webhook(healer, kube):
    client = create_app(healer).test_client()
    payload = {"alerts": [alert("BackendDown"), alert("Watchdog")]}

    response = client.post("/alerts", json=payload)

    assert response.status_code == 200
    assert response.get_json()["handled"] == 1
    assert client.get("/actions").get_json()[0]["result"] == "done"
    assert client.get("/healthz").get_json() == {"status": "ok", "dry_run": False}
    assert b"healer_actions_total" in client.get("/metrics").data
