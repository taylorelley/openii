#!/bin/sh
# Docker-in-Docker daemon for openii: trust any extra CAs from docker/certs
# (so image pulls work behind a TLS-inspecting proxy), then start dockerd.
set -e
if ls /openii-certs/*.crt >/dev/null 2>&1; then
  cp /openii-certs/*.crt /usr/local/share/ca-certificates/
  update-ca-certificates >/dev/null 2>&1 || true
fi
exec dockerd-entrypoint.sh "$@"
