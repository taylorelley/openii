#!/usr/bin/env bash
# OpenII container self-test: bin/openii-docker selftest
#
# Offline except for one small image pull (SELFTEST_IMAGE) into the
# Docker-in-Docker daemon, if it is not already there. Checks:
#   1. unit tests + engine integration tests (lm engine through the meter,
#      reasoning off/on, as the sandbox user; a real tau2 simulation) against
#      a fake model server
#   2. Docker plumbing each engine relies on, via DinD
#   3. credential isolation: the lm sandbox user cannot use Docker
set -uo pipefail
cd /opt/openii
IMG="${SELFTEST_IMAGE:-alpine:3.20}"
fail=0
ok()   { echo "PASS  $*"; }
bad()  { echo "FAIL  $*"; fail=1; }

echo "== 1. tests"
if .venv/bin/python -m pytest -q -p no:cacheprovider tests; then ok "tests"; else bad "tests"; fi

echo "== 2. docker plumbing"
if docker info >/dev/null 2>&1; then ok "daemon reachable ($DOCKER_HOST)"; else bad "daemon reachable"; fi
docker image inspect "$IMG" >/dev/null 2>&1 || docker pull -q "$IMG" >/dev/null
P=/opt/openii/results/.selftest; rm -rf "$P"; mkdir -p "$P/logs"
cat > "$P/compose.yaml" <<YAML
services:
  client:
    image: $IMG
    command: ["sh", "-c", "echo written-by-task-container > /logs/probe.txt"]
    volumes:
      - $P/logs:/logs
YAML
docker compose -f "$P/compose.yaml" -p openii-selftest up --abort-on-container-exit >/dev/null 2>&1
docker compose -f "$P/compose.yaml" -p openii-selftest down >/dev/null 2>&1
if [ "$(cat "$P/logs/probe.txt" 2>/dev/null)" = written-by-task-container ]; then
  ok "Terminal-Bench pattern: compose + bind mount of the results folder"
else bad "compose bind mount (is ./results mounted at the same path in dind?)"; fi
rm -rf "$P"
out=$(vendor/swe-bench/.venv/bin/python - "$IMG" 2>/dev/null <<'PY'
import sys
from minisweagent.environments.docker import DockerEnvironment
env = DockerEnvironment(image=sys.argv[1], cwd="/", pull_timeout=60, interpreter=["sh", "-c"])
print(env.execute({"command": "echo sandbox-ok"})["output"].strip())
env.cleanup()
PY
)
# mini-swe-agent prints a banner and log lines too; look for our line
if grep -qx sandbox-ok <<<"$out"; then ok "SWE-bench agent sandbox (mini-swe-agent docker env)"
else bad "mini-swe-agent docker env: $(tail -3 <<<"$out")"; fi
for v in swe-bench terminal-bench; do
  if vendor/$v/.venv/bin/python -c "import docker; assert docker.from_env().ping()" 2>/dev/null; then
    ok "Docker SDK ($v venv)"; else bad "Docker SDK ($v venv)"; fi
done

echo "== 3. credential isolation"
if [ -n "${OPENII_SANDBOX_UID:-}" ]; then
  as_sandbox() { setpriv --reuid="$OPENII_SANDBOX_UID" --regid="$OPENII_SANDBOX_GID" \
                   --clear-groups --no-new-privs -- "$@"; }
  if as_sandbox cat "$DOCKER_CERT_PATH/key.pem" >/dev/null 2>&1; then
    bad "sandbox user can read the Docker client key"; else ok "sandbox user cannot read the Docker key"; fi
  if as_sandbox docker info >/dev/null 2>&1; then
    bad "sandbox user can reach the Docker daemon"; else ok "sandbox user cannot reach the Docker daemon"; fi
  if [ -e /certs/ca ]; then bad "DinD CA key directory mounted in OpenII"; else ok "DinD CA key not mounted"; fi
else
  bad "no sandbox user configured (OPENII_SANDBOX_UID unset)"
fi

echo
[ "$fail" = 0 ] && echo "selftest: ALL PASSED" || echo "selftest: FAILURES above"
exit "$fail"
