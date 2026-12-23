#!/usr/bin/env bash
# Runs a local Rivet engine with its own data folder (build/engine), so an engine you already use is left alone.
# RIVET_ENGINE=/path/to/rivet-engine picks the program. Only for local tests: the admin token is the word "default".
set -euo pipefail
cd "$(dirname "$0")"
D=$PWD/build/engine
E=${RIVET_ENGINE:-$HOME/.rivetkit/engine/v3/3.1.4/rivet-engine-aarch64-apple-darwin}
[ -x "$E" ] || { echo "no engine at $E; see README.md"; exit 1; }
mkdir -p "$D/depot/log" "$D/depot/objects"
cat > "$D/config.json" <<'J'
{
  "topology": {
    "datacenter_label": 1,
    "datacenters": {
      "default": {
        "datacenter_label": 1,
        "is_leader": true,
        "peer_url": "http://127.0.0.1:6421",
        "public_url": "http://127.0.0.1:6420/"
      }
    }
  }
}
J
export RIVET__API_PEER__HOST="127.0.0.1"
export RIVET__API_PEER__PORT="6421"
export RIVET__GUARD__HOST="127.0.0.1"
export RIVET__GUARD__PORT="6420"
export RIVET__METRICS__HOST="127.0.0.1"
export RIVET__METRICS__PORT="6430"
export RIVET__OBJECT_STORAGE__PRIMARY__FILE_SYSTEM__PATH="$D/depot/objects"
export RIVET__PEGBOARD__NODE_LOST_THRESHOLD="7000"
export RIVET__RUNTIME__FORCE_SHUTDOWN_DURATION="10"
export RIVET__RUNTIME__GUARD_SHUTDOWN_DURATION="1"
export RIVET__RUNTIME__WORKER_SHUTDOWN_DURATION="1"
export RIVET__STORAGE__AUTO_PROVISION_PARTITIONS="1"
export RIVET__STORAGE__BALANCING__ENABLED="false"
export RIVET__STORAGE__COLD_STORE__DISK_CACHE_BYTES="0"
export RIVET__STORAGE__LOG_DIRECTORY="$D/depot/log"
export RIVET__STORAGE__LOG_SHARD__MAX_DISK_BYTES="4294967296"
export RIVET__STORAGE__STOP_TEARDOWN_MS="2000"
export RIVET__STORAGE__STOP_TIMEOUT_MS="6000"
export RIVET__STORAGE__WRITE_TO_COLD_AFTER_MS="5000"
export RIVET__AUTH__ADMIN_TOKEN=default
echo "engine on http://127.0.0.1:6420, log in build/engine/engine.log"
exec "$E" --config "$D/config.json" > "$D/engine.log" 2>&1
