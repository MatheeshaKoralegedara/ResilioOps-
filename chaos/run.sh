#!/usr/bin/env bash
# Chaos experiments: break one thing on purpose while traffic flows, and check that the
# system keeps its promise. See chaos/README.md.
#
#   bash chaos/run.sh                      # every experiment that applies to this cluster
#   bash chaos/run.sh redis-freeze ...     # only these
set -euo pipefail

NS=${CHAOS_NAMESPACE:-resilioops}
LOAD_POD=chaos-load
CURL_IMAGE=curlimages/curl:8.11.1
WORK=$(mktemp -d)
SUMMARY=${GITHUB_STEP_SUMMARY:-/dev/null}
RESULTS=()

log() { printf '[%s] %s\n' "$(date +%H:%M:%S)" "$*"; }

cleanup() {
  kubectl delete pod -n "$NS" "$LOAD_POD" --ignore-not-found --wait=false >/dev/null 2>&1 || true
  rm -rf "$WORK"
}
trap cleanup EXIT

record() { # name, PASS|FAIL|SKIP, detail
  RESULTS+=("$1|$2|$3")
  log "$2: $1 - $3"
}

psql_count() {
  kubectl exec -n "$NS" deploy/postgres -- sh -c \
    'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "SELECT count(*) FROM visitors"'
}

steady_state() {
  kubectl wait -n "$NS" --for=condition=available deploy/backend deploy/postgres deploy/redis \
    --timeout=300s >/dev/null
  kubectl wait -n "$NS" --for=jsonpath='{.status.readyReplicas}'=2 deploy/backend \
    --timeout=300s >/dev/null
}

# Traffic: one request every 0.2s through the backend Service, as a user would see it.
# Each log line: <unix time> <response body> <HTTP code> <seconds>  (code 000 = no answer)
start_load() {
  kubectl delete pod -n "$NS" "$LOAD_POD" --ignore-not-found --wait >/dev/null
  kubectl run "$LOAD_POD" -n "$NS" --restart=Never --image="$CURL_IMAGE" --command -- sh -c '
    while true; do
      out=$(curl -s --max-time 5 -w " %{http_code} %{time_total}" http://backend:5000/ | tr -d "\n")
      echo "$(date +%s) $out"
      sleep 0.2
    done' >/dev/null
  kubectl wait -n "$NS" --for=condition=Ready "pod/$LOAD_POD" --timeout=300s >/dev/null
  sleep 5
}

stop_load() { # file to save the traffic log to
  kubectl logs -n "$NS" "$LOAD_POD" >"$1"
  kubectl delete pod -n "$NS" "$LOAD_POD" --wait=false >/dev/null
}

# Prints: requests failed slowest_seconds last_failure_time from_postgres from_cache
traffic_stats() { # file, only count from_postgres/from_cache after this unix time
  awk -v since="${2:-0}" '
    { total++
      code = $(NF-1); secs = $NF + 0
      if (secs > slowest) slowest = secs
      if (code != 200) { failed++; last_fail = $1 }
      else if ($1 >= since && /postgresql/) pg++
      else if ($1 >= since && /redis-cache/) cache++ }
    END { printf "%d %d %.2f %d %d %d\n", total, failed, slowest, last_fail, pg, cache }' "$1"
}

exp_backend_pod_kill() {
  local name="backend-pod-kill" file="$WORK/backend-pod-kill.log" pod
  steady_state
  start_load
  pod=$(kubectl get pod -n "$NS" -l app=backend -o jsonpath='{.items[0].metadata.name}')
  log "Fault: deleting backend pod $pod; the other replica should take all traffic"
  kubectl delete pod -n "$NS" "$pod" --wait=false >/dev/null
  sleep 30
  steady_state
  sleep 5
  stop_load "$file"

  local total failed slowest _
  read -r total failed slowest _ _ _ < <(traffic_stats "$file")
  if [ "$failed" -eq 0 ]; then
    record "$name" PASS "$total requests, none failed, slowest ${slowest}s"
  else
    record "$name" FAIL "$failed of $total requests failed while a pod was replaced"
  fi
}

exp_redis_freeze() {
  local name="redis-freeze" file="$WORK/redis-freeze.log" t0
  steady_state
  start_load
  log "Fault: freezing Redis for 30s; the backend should serve from PostgreSQL"
  t0=$(date +%s)
  kubectl exec -n "$NS" deploy/redis -- redis-cli CLIENT PAUSE 30000 ALL >/dev/null
  # freeze + Redis readiness + the backend's 10s cache cooldown, with room to spare
  sleep 75
  stop_load "$file"

  local total failed slowest pg cache _
  read -r total failed slowest _ pg _ < <(traffic_stats "$file" "$t0")
  read -r _ _ _ _ _ cache < <(traffic_stats "$file" $((t0 + 30)))
  if [ "$failed" -eq 0 ] && awk "BEGIN { exit !($slowest < 3) }" && [ "$cache" -gt 0 ]; then
    record "$name" PASS "$total requests, none failed, slowest ${slowest}s; $pg answered by PostgreSQL, cache back by itself"
  else
    record "$name" FAIL "$failed of $total failed, slowest ${slowest}s, $cache cached answers after the freeze (expected: 0 failed, under 3s, cache back)"
  fi
}

exp_postgres_outage() {
  local name="postgres-outage" file="$WORK/postgres-outage.log" t0 before after
  steady_state
  before=$(psql_count)
  start_load
  log "Fault: deleting the PostgreSQL pod; its data is on a volume and must survive"
  t0=$(date +%s)
  kubectl delete pod -n "$NS" -l app=postgres --wait=false >/dev/null
  sleep 20
  steady_state
  sleep 40   # longer than the 30s cache, so answers come from PostgreSQL again
  stop_load "$file"
  after=$(psql_count)

  local total failed slowest last_fail pg recovery
  read -r total failed slowest last_fail _ _ < <(traffic_stats "$file")
  read -r _ _ _ _ pg _ < <(traffic_stats "$file" "$((last_fail > t0 ? last_fail : t0))")
  recovery=$(( failed > 0 ? last_fail - t0 : 0 ))
  if [ "$after" -ge "$before" ] && awk "BEGIN { exit !($slowest < 5) }" && [ "$pg" -gt 0 ]; then
    record "$name" PASS "rows $before -> $after, $failed of $total requests failed (none hung), users saw errors for ${recovery}s, recovered by itself"
  else
    record "$name" FAIL "rows $before -> $after, slowest ${slowest}s, $pg PostgreSQL answers after recovery (expected: no rows lost, under 5s, recovered)"
  fi
}

# Needs Prometheus, Alertmanager and the healer, so it runs only on the real cluster.
exp_healer() {
  local name="healer" file="$WORK/healer.log" key before now t0 healed=""
  if [ -z "$(kubectl get prometheus -A -o name 2>/dev/null)" ] ||
     ! kubectl get deploy -n monitoring resilioops-healer >/dev/null 2>&1; then
    record "$name" SKIP "needs Prometheus, Alertmanager and the healer"
    return
  fi
  key='{.spec.template.metadata.annotations.kubectl\.kubernetes\.io/restartedAt}'
  steady_state
  before=$(kubectl get deploy redis -n "$NS" -o jsonpath="$key")
  start_load
  log "Fault: freezing Redis until something fixes it (at most 5 minutes)"
  t0=$(date +%s)
  kubectl exec -n "$NS" deploy/redis -- redis-cli CLIENT PAUSE 300000 ALL >/dev/null
  while [ $(( $(date +%s) - t0 )) -lt 300 ]; do
    now=$(kubectl get deploy redis -n "$NS" -o jsonpath="$key")
    if [ "$now" != "$before" ]; then healed=$(( $(date +%s) - t0 )); break; fi
    sleep 5
  done
  kubectl rollout status deploy/redis -n "$NS" --timeout=300s >/dev/null || true
  stop_load "$file"

  local total failed
  read -r total failed _ _ _ _ < <(traffic_stats "$file")
  if [ -n "$healed" ] && [ "$failed" -eq 0 ]; then
    record "$name" PASS "healer restarted Redis ${healed}s after it froze; $total requests, none failed"
  elif [ -z "$healed" ]; then
    record "$name" FAIL "Redis was not restarted within 5 minutes (healer log: kubectl logs -n monitoring deploy/resilioops-healer)"
  else
    record "$name" FAIL "healer restarted Redis after ${healed}s, but $failed of $total requests failed"
  fi
}

ALL=(backend-pod-kill redis-freeze postgres-outage healer)
if [ $# -gt 0 ]; then EXPERIMENTS=("$@"); else EXPERIMENTS=("${ALL[@]}"); fi

for exp in "${EXPERIMENTS[@]}"; do
  case "$exp" in
    backend-pod-kill|redis-freeze|postgres-outage|healer) ;;
    *) echo "Unknown experiment: $exp (choose from: ${ALL[*]})" >&2; exit 2 ;;
  esac
done

for exp in "${EXPERIMENTS[@]}"; do
  log "=== $exp ==="
  "exp_${exp//-/_}"
done

{
  echo "### Chaos experiments"
  echo
  echo "| Experiment | Result | Detail |"
  echo "|---|---|---|"
  for r in "${RESULTS[@]}"; do
    IFS='|' read -r n s d <<<"$r"
    echo "| $n | $s | $d |"
  done
} | tee -a "$SUMMARY"

for r in "${RESULTS[@]}"; do
  case "$r" in *"|FAIL|"*) exit 1 ;; esac
done
