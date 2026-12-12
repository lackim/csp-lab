#!/usr/bin/env bash
set -euo pipefail

integration_dir=$(mktemp -d)
export XDG_STATE_HOME="$integration_dir/state"
export CSP_LAB_PROJECT="csp-lab-py-$(printf '%08x%08x' "$$" "$RANDOM")"
recovery_file="$integration_dir/recovery-project"

cleanup() {
  integration_status=$?
  trap - EXIT
  cleanup_failed=0
  if [ -s "$recovery_file" ]; then
    uv run --locked csp-lab cleanup "$(cat "$recovery_file")" || cleanup_failed=1
  fi
  uv run --locked csp-lab down || cleanup_failed=1
  uv run --locked csp-lab cleanup "$CSP_LAB_PROJECT" || cleanup_failed=1
  if [ "$cleanup_failed" = 0 ]; then
    rm -rf "$integration_dir"
  else
    printf 'Cleanup incomplete for %s; state retained in %s\n' \
      "$CSP_LAB_PROJECT" "$XDG_STATE_HOME" >&2
    if [ "$integration_status" = 0 ]; then
      integration_status=1
    fi
  fi
  exit "$integration_status"
}
trap cleanup EXIT

# Run a fault scenario and print its result when an invariant did not hold.
fault_held() {
  local result
  result=$(uv run --locked csp-lab fault "$@" --json) || { printf '%s\n' "$result" >&2; return 1; }
}

for protocol in 1 2; do
  uv run --locked csp-lab up --protocol "$protocol" --build
  bash test/network-isolation.sh "$CSP_LAB_PROJECT"
  uv run --locked csp-lab status --json
  uv run --locked csp-lab doctor --json
  uv run --locked csp-lab send 2 --payload 00ff --json | grep -q '"replied":true,"reply":"00ff"'
  uv run --locked csp-lab stats 3 --json
  uv run --locked csp-lab soak 2 --count 500 --size 128 --json
  fault_held node-kill
  fault_held hub-restart
  uv run --locked python tests/mcp_smoke.py
  uv run --locked csp-lab down
done

# A libcsp 1.x node beside a libcsp 2.x node on one CSP v1 network.
uv run --locked csp-lab up --protocol 1 --build --legacy-node 3 --json | grep -q '"legacyNodes":\[3\]'
uv run --locked csp-lab topology --json | grep -q '"legacyNodes":\[3\]'
uv run --locked csp-lab doctor --json
for node in 2 3; do
  uv run --locked csp-lab send "$node" --payload 00ff --json | grep -q '"replied":true,"reply":"00ff"'
  uv run --locked csp-lab stats "$node" --json
  uv run --locked csp-lab soak "$node" --count 500 --size 128 --json
  fault_held node-kill --node "$node"
done
fault_held hub-restart
uv run --locked python tests/mcp_smoke.py
uv run --locked csp-lab down

# A caller's libcsp checkout must be what gets compiled, and the lab must say so.
libcsp_dir="$integration_dir/libcsp"
git clone --quiet vendor/libcsp "$libcsp_dir"
libcsp_rev=$(git -C "$libcsp_dir" rev-parse HEAD)
printf '\n#error csp-lab-local-libcsp-marker\n' >> "$libcsp_dir/src/csp_init.c"
if uv run --locked csp-lab up --protocol 2 --libcsp-path "$libcsp_dir" \
  > "$integration_dir/marker.log" 2>&1; then
  echo "up succeeded although the local libcsp checkout cannot compile" >&2
  exit 1
fi
grep -q csp-lab-local-libcsp-marker "$integration_dir/marker.log"
git -C "$libcsp_dir" checkout --quiet -- src/csp_init.c
for protocol in 1 2; do
  uv run --locked csp-lab up --protocol "$protocol" --libcsp-path "$libcsp_dir" --json \
    > "$integration_dir/up.json"
  uv run --locked csp-lab doctor --json > "$integration_dir/doctor.json"
  LIBCSP_DIR="$libcsp_dir" LIBCSP_REV="$libcsp_rev" INTEGRATION_DIR="$integration_dir" \
    uv run --locked python - <<'PY'
import json
import os
from pathlib import Path

directory = Path(os.environ["INTEGRATION_DIR"])
expected = {
    "source": "local",
    "path": str(Path(os.environ["LIBCSP_DIR"]).resolve()),
    "version": "2.1",
    "revision": os.environ["LIBCSP_REV"],
    "labPatch": "applied",
}
up = json.loads((directory / "up.json").read_text())
doctor = json.loads((directory / "doctor.json").read_text())
assert up["libcsp"] == expected, up
assert doctor["healthy"] and doctor["libcsp"] == expected, doctor
PY
  uv run --locked python tests/mcp_smoke.py
  uv run --locked csp-lab down
done

uv run --locked csp-lab up --protocol 2 --build
uv run --locked python - <<'PY'
import subprocess

from csp_lab import Lab

for protocol in (1, 2):
    with Lab(protocol=protocol, build=True) as lab:
        project = lab.project
        assert lab.ping(2).reachable
        assert lab.topology().protocol == protocol
        assert lab.diagnose().healthy
    assert subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"label=com.docker.compose.project={project}"],
        capture_output=True, text=True, check=True,
    ).stdout.strip() == ""
    assert subprocess.run(
        ["docker", "image", "inspect", f"csp-lab-native:{project}"],
        capture_output=True, check=False,
    ).returncode != 0
PY
uv run --locked csp-lab status --json
printf '{"protocol":' > "$XDG_STATE_HOME/csp-lab/state.json"
uv run --locked csp-lab down
[ -z "$(docker ps -aq --filter "label=com.docker.compose.project=$CSP_LAB_PROJECT")" ]

RECOVERY_FILE="$recovery_file" uv run --locked python - <<'PY'
import os
from pathlib import Path

from csp_lab import Lab

lab = Lab(protocol=2, build=True)
lab.__enter__()
Path(os.environ["RECOVERY_FILE"]).write_text(lab.project)
os._exit(0)
PY
recovery_project=$(cat "$recovery_file")
[ -n "$(docker ps -aq --filter "label=com.docker.compose.project=$recovery_project")" ]
uv run --locked csp-lab cleanup "$recovery_project"
[ -z "$(docker ps -aq --filter "label=com.docker.compose.project=$recovery_project")" ]
! docker image inspect "csp-lab-native:$recovery_project" >/dev/null 2>&1
: > "$recovery_file"

uv run --locked python tests/probe_recovery.py
uv run --locked python tests/custom_node_lifecycle.py
uv run --locked python tests/custom_node_requests.py
uv run --locked python tests/custom_node_artifacts.py
uv run --locked python tests/custom_node_pytest.py
