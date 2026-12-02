# OpenII runner image. Engines that need Docker (SWE-bench, Terminal-Bench)
# talk to a Docker-in-Docker daemon over DOCKER_HOST; see docker-compose.yml.
#
# Two stages: engines are provisioned in the full Python image (it has git, so
# no OS package mirror is needed), then copied into the slim image of the SAME
# Python version, so the venvs' interpreter links stay valid.
ARG PYTHON_VERSION=3.12.16

FROM docker:28.5.2-cli AS dockercli

# ---------------------------------------------------------------- builder --
FROM python:${PYTHON_VERSION}-bookworm AS builder

# Extra CAs (e.g. a TLS-inspecting proxy): drop *.crt files into docker/certs/
# before building. Trusted here (git, uv, pip) and in the runtime image.
COPY docker/certs/ /usr/local/share/ca-certificates/openii/
RUN update-ca-certificates
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    UV_NATIVE_TLS=1 \
    UV_PYTHON_DOWNLOADS=never \
    UV_CACHE_DIR=/opt/uv-cache \
    UV_LINK_MODE=hardlink

RUN pip install --no-cache-dir uv==0.11.32

WORKDIR /opt/openii
COPY . .
# Provision all engines (pinned). uv hard-links every installed file from its
# cache, so a wheel shared by several engine venvs (pyarrow, pandas, litellm,
# ...) is stored once; deleting the cache afterwards keeps the shared copy.
# Then drop what a run never reads: git metadata, tau2's published
# leaderboard results (~0.6 GB), and tau2's non-English language packs and
# opt-in extensions (~0.15 GB). Keep multilingual/en: tau2 loads the English
# pack on every run (default user persona, run artifacts).
RUN bin/setup.sh \
 && rm -rf "$UV_CACHE_DIR" vendor/*/.git vendor/tau2-bench/data/tau2/results \
 && cd vendor/tau2-bench/data/tau2 \
 && rm -rf multilingual_extensions multilingual/es multilingual/hi \
           multilingual/ko multilingual/pt multilingual/zh \
 && test -d multilingual/en

# ---------------------------------------------------------------- runtime --
FROM python:${PYTHON_VERSION}-slim-bookworm

# docker CLI + compose/buildx plugins (Terminal-Bench drives `docker compose`)
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=dockercli /usr/local/libexec/docker/cli-plugins /usr/local/libexec/docker/cli-plugins

COPY docker/certs/ /usr/local/share/ca-certificates/openii/
RUN update-ca-certificates
ENV SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt \
    REQUESTS_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt \
    PIP_CERT=/etc/ssl/certs/ca-certificates.crt \
    PYTHONUNBUFFERED=1

# --link keeps the builder's hard links (shared files stay single copies)
COPY --link --from=builder /opt/openii /opt/openii
WORKDIR /opt/openii

ENTRYPOINT ["/opt/openii/docker/entrypoint.sh"]
CMD ["--help"]
