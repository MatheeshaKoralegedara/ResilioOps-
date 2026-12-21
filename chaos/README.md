# Chaos experiments

Each experiment breaks one thing on purpose while a test pod sends a request to the backend
every 0.2 seconds, the way a user would. It then checks that the system kept its promise.
Every fault undoes itself or is undone by Kubernetes, so nothing has to be cleaned up by hand.

| Experiment | Fault | Promise (fails the run if broken) |
|---|---|---|
| `backend-pod-kill` | Delete one of the two backend pods | No request fails |
| `redis-freeze` | Freeze Redis for 30 seconds | No request fails, none takes 3 seconds or more, and the cache comes back by itself |
| `postgres-outage` | Delete the PostgreSQL pod | No row is lost, no request hangs (5s), and the backend recovers by itself |
| `healer` | Freeze Redis until something fixes it | The auto-healer restarts Redis within 5 minutes and no request fails |

`healer` needs Prometheus, Alertmanager and the healer, so it runs only on the real cluster
(it is skipped elsewhere). The other three also run in CI on every pull request, on a fresh kind
cluster; the results table is in the run summary.

## Run

From Ubuntu, in the repo folder:

```bash
bash chaos/run.sh                     # all four, about 8 minutes
bash chaos/run.sh redis-freeze        # one
```

The run ends with a results table and exits with an error if any promise was broken.
The `healer` experiment also sends the usual alerts and an "Auto-healer: done" message to
Discord. Wait 5 minutes before running it again: the healer leaves a target alone for 5 minutes
after acting on it.

## Results on the laptop cluster (2026-12-21)

| Experiment | Result |
|---|---|
| backend-pod-kill | Before the fix, 1 of 3 runs had a failed request (1 of 196). After it: 5 of 5 runs, 990 requests, none failed |
| redis-freeze | 311 requests, none failed, slowest 1.07s; 105 answered by PostgreSQL while Redis was frozen |
| postgres-outage | No rows lost; 2 of 285 requests failed, for 10 seconds, then the backend recovered by itself |
| healer | Healer restarted Redis 128 seconds after it froze; 568 requests, none failed |

### What chaos found

- **Requests failed when a backend pod was deleted.** Kubernetes stops a pod at the same time
  as it removes it from the Service, so for a moment traffic still went to a pod that was
  shutting down. Fix: the backend now waits 5 seconds before stopping (`preStop` in
  `kubernetes/backend/backend-deployment.yaml`).
- **A PostgreSQL outage is visible to users for about 10 seconds.** That is expected with one
  PostgreSQL pod: the cache hides most of it, and the requests that fail get a quick error
  rather than hanging. Removing it needs a PostgreSQL replica, which is more than this laptop
  cluster can run.
