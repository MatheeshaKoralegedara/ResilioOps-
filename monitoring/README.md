# Monitoring

Prometheus collects metrics, Grafana shows them, and Alertmanager sends alerts to Discord.
Everything here runs in the `monitoring` namespace of the local `kind` cluster in WSL.

## 1. Install Helm

```bash
curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
```

## 2. Store the Discord webhook as a Secret

The webhook URL is a password: anyone who has it can post to your channel. Keep it out of git.

```bash
kubectl create namespace monitoring
kubectl create secret generic alertmanager-discord -n monitoring \
  --from-literal=webhook-url='https://discord.com/api/webhooks/...'
```

## 3. Load the Discord routing

```bash
kubectl apply -f alertmanager-discord-config.yaml
```

This `AlertmanagerConfig` holds the routes and the Discord receiver. The Prometheus
operator reads the webhook URL from the Secret in step 2.

## 4. Install the stack

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
helm upgrade --install kube-stack prometheus-community/kube-prometheus-stack \
  --namespace monitoring --version 86.1.0 -f ../alerts/alertmanager-config.yaml
```

The release name must stay `kube-stack`: Prometheus only loads ServiceMonitors and
rules labelled `release: kube-stack`.

If alerts keep using an old config, check the operator's log:

```bash
kubectl logs -n monitoring deploy/kube-stack-kube-prometheus-operator | grep -i error | tail -5
```

## 5. Scrape the backend and load the alerts

```bash
kubectl apply -f backend-servicemonitor.yaml -f backend-alerts.yaml
kubectl get pods -n monitoring
```

| Alert | Fires when |
|---|---|
| BackendDown | No backend pod has been reachable for 30s (also when all pods are gone) |
| BackendPodDown | One backend pod has been unreachable for 1 minute |
| DeploymentUnavailable | Any deployment in `resilioops` has had no ready pods for 1 minute |
| HighCPUUsage / HighMemoryUsage | A container uses over 80% of its limit for 2 minutes |

## 6. Open the dashboards

Get the Grafana password (user `admin`):

```bash
kubectl get secret -n monitoring kube-stack-grafana -o jsonpath="{.data.admin-password}" | base64 --decode; echo
```

Forward the ports, then open the address in your Windows browser:

```bash
kubectl port-forward -n monitoring svc/kube-stack-grafana 3000:80                         # http://localhost:3000
kubectl port-forward -n monitoring svc/kube-stack-kube-prometheus-prometheus 9090:9090     # http://localhost:9090
kubectl port-forward -n monitoring svc/kube-stack-kube-prometheus-alertmanager 9093:9093   # http://localhost:9093
```

## 7. The ResilioOps dashboard

In Grafana, open **Dashboards → ResilioOps overview**. It is the whole system on one page:

| Row | Shows |
|---|---|
| Now | Backend pods ready, PostgreSQL, Redis and the auto-healer up or down, requests per second, error share, p95 response time, alerts firing |
| Traffic | Requests by HTTP status, and response time (p50, p95, p99) |
| Alerts and auto-healer | Warning and critical alerts firing now, and what the healer decided in the selected time range |
| Backups | Time since the last good backup, time to the next one, and the recent backup runs |
| Resources | CPU and memory of each pod as a share of its limit, and container restarts |

The dashboard is the ConfigMap `dashboard-resilioops.yaml`, which Argo CD deploys and Grafana
loads because of its `grafana_dashboard: "1"` label. Changes made in the Grafana UI are lost
when Grafana restarts: to keep one, use **Export → Export as JSON** and replace the JSON in
that file.

Run `bash chaos/run.sh` with the dashboard open to watch an outage and the recovery happen.
