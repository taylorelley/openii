#!/usr/bin/env bash
# OpenII container entrypoint.
#   run ... | report ... | profiles   openii CLI (same as bin/run, bin/report)
#   test [pytest args]                offline unit + integration tests
#   selftest                          tests + Docker plumbing + isolation checks
#   shell                             interactive bash
#   anything else                     executed as-is
set -euo pipefail
cd /opt/openii

wait_for_docker() {
  [ -n "${DOCKER_HOST:-}" ] || [ -S /var/run/docker.sock ] || {
    echo "OpenII: no Docker daemon configured (set DOCKER_HOST); SWE-bench and" \
         "Terminal-Bench will fail" >&2
    return 0
  }
  for _ in $(seq 1 60); do
    docker info >/dev/null 2>&1 && return 0
    sleep 2
  done
  echo "OpenII: Docker daemon at ${DOCKER_HOST:-/var/run/docker.sock} not reachable" >&2
  exit 1
}

# Certificates in docker/certs replace the profile's ca_bundle (a host path
# that does not exist in here); the runners also inject this bundle into
# Terminal-Bench task containers.
if ls docker/certs/*.crt >/dev/null 2>&1; then
  cat docker/certs/*.crt > /tmp/openii-ca.pem
  export OPENII_CA_BUNDLE=/tmp/openii-ca.pem
fi

# One trust store for Python/OpenSSL clients: system CAs (incl. docker/certs)
# + the Docker-in-Docker CA. requests lets REQUESTS_CA_BUNDLE override the CA
# the Docker SDK sets for a TLS daemon, so the DinD CA must be in it.
if [ -n "${DOCKER_CERT_PATH:-}" ] && [ -f "$DOCKER_CERT_PATH/ca.pem" ]; then
  cat /etc/ssl/certs/ca-certificates.crt "$DOCKER_CERT_PATH/ca.pem" > /tmp/openii-trust.pem
  export SSL_CERT_FILE=/tmp/openii-trust.pem REQUESTS_CA_BUNDLE=/tmp/openii-trust.pem
fi

# lm-eval (which executes HumanEval's model-written code) runs as this
# unprivileged user: it cannot read the Docker client key under /root, so
# generated code cannot drive the privileged Docker-in-Docker daemon.
if [ "$(id -u)" = 0 ] && id nobody >/dev/null 2>&1; then
  export OPENII_SANDBOX_UID="$(id -u nobody)" OPENII_SANDBOX_GID="$(id -g nobody)"
  export OPENII_SANDBOX_HOME=/cache/sandbox
  mkdir -p "$OPENII_SANDBOX_HOME"
  chown "$OPENII_SANDBOX_UID:$OPENII_SANDBOX_GID" "$OPENII_SANDBOX_HOME"
fi

case "${1:-}" in
  run|prefetch)
    wait_for_docker
    exec .venv/bin/python -m openii.cli "$@" ;;
  report|profiles)
    exec .venv/bin/python -m openii.cli "$@" ;;
  compare)
    shift
    exec .venv/bin/python -m openii.compare "$@" ;;
  selftest)
    wait_for_docker
    exec docker/selftest.sh ;;
  test)
    shift
    exec .venv/bin/python -m pytest -q "$@" ;;
  shell)
    exec bash ;;
  ""|-h|--help)
    exec .venv/bin/python -m openii.cli --help ;;
  *)
    exec "$@" ;;
esac
