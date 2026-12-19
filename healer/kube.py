"""The Kubernetes calls the healer needs, and nothing more."""

from datetime import UTC, datetime

from kubernetes import client, config
from kubernetes.client.rest import ApiException


class KubeOps:
    def __init__(self):
        try:
            config.load_incluster_config()
        except config.ConfigException:
            config.load_kube_config()
        self.apps = client.AppsV1Api()
        self.core = client.CoreV1Api()

    def deployment_status(self, namespace, name):
        d = self.apps.read_namespaced_deployment(name, namespace)
        return d.spec.replicas or 0, d.status.updated_replicas or 0

    def restart_deployment(self, namespace, name):
        """Same as kubectl rollout restart: a rolling, zero-downtime restart."""
        now = datetime.now(UTC).isoformat()
        patch = {
            "spec": {
                "template": {
                    "metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": now}}
                }
            }
        }
        self.apps.patch_namespaced_deployment(name, namespace, patch)

    def pod_ready(self, namespace, name):
        try:
            pod = self.core.read_namespaced_pod(name, namespace)
        except ApiException as exc:
            if exc.status == 404:
                return None
            raise
        return any(c.type == "Ready" and c.status == "True" for c in pod.status.conditions or [])

    def delete_pod(self, namespace, name):
        self.core.delete_namespaced_pod(name, namespace)

    def diagnose_pod(self, namespace, name):
        try:
            pod = self.core.read_namespaced_pod(name, namespace)
            image = pod.spec.containers[0].image
            restarts = sum(c.restart_count for c in pod.status.container_statuses or [])
            logs = self.core.read_namespaced_pod_log(
                name, namespace, tail_lines=5, previous=restarts > 0
            )
        except ApiException as exc:
            return f"could not inspect pod: {exc.reason}"
        last = " | ".join(line for line in logs.splitlines() if line.strip())[-500:]
        return f"image {image}, {restarts} restarts. Last log lines: {last}"
