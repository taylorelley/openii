"""Shared plumbing: profiles, run dirs, subprocess helpers."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent  # repo root
PROFILES_DIR = ROOT / "profiles"
RESULTS_DIR = ROOT / "results"
TASKS_DIR = ROOT / "openii" / "tasks"


class ConfigError(RuntimeError):
    pass


@dataclass
class Profile:
    name: str
    label: str
    base_url: str  # FULL chat-completions URL
    model: str
    api_key: str = ""
    api_key_env: str | None = None
    ca_bundle: str | None = None
    thinking_disable: dict = field(default_factory=dict)
    concurrency: int = 4
    gen_cap: int | None = None  # clamp max_gen_toks for cap_gen tasks (API timeout)
    hf_token_env: str | None = None  # env var with an HF token (gated datasets: GPQA)
    notes: str = ""

    @classmethod
    def load(cls, name: str) -> "Profile":
        p = PROFILES_DIR / f"{name}.yaml"
        if not p.exists():
            available = sorted(q.stem for q in PROFILES_DIR.glob("*.yaml"))
            raise ConfigError(
                f"profile '{name}' not found in {PROFILES_DIR} (have: {available})"
            )
        d = yaml.safe_load(p.read_text())
        prof = cls(
            name=d["name"],
            label=d.get("label", d["name"]),
            base_url=d["base_url"].rstrip("/"),
            model=d["model"],
            api_key=d.get("api_key", ""),
            api_key_env=d.get("api_key_env"),
            ca_bundle=d.get("ca_bundle"),
            thinking_disable=d.get("thinking_disable") or {},
            concurrency=int(d.get("concurrency", 4)),
            gen_cap=d.get("gen_cap"),
            hf_token_env=d.get("hf_token_env"),
            notes=d.get("notes", ""),
        )
        if not prof.api_key:
            if prof.api_key_env:
                prof.api_key = os.environ.get(prof.api_key_env, "")
            else:
                raise ConfigError(
                    f"profile '{name}': set api_key or api_key_env"
                )
        if not prof.api_key:
            raise ConfigError(
                f"profile '{name}': api key empty (env {prof.api_key_env} not set?)"
            )
        _check_base_url(prof.base_url, f"profile '{name}'")
        return prof

    @classmethod
    def adhoc(
        cls, label: str, base_url: str, model: str, api_key_env: str | None
    ) -> "Profile":
        _check_base_url(base_url.rstrip("/"), "ad-hoc run")
        key = os.environ.get(api_key_env or "", "")
        if not key:
            raise ConfigError("ad-hoc run: --api-key-env must point at a set env var")
        return cls(
            name=label,
            label=label,
            base_url=base_url.rstrip("/"),
            model=model,
            api_key=key,
            api_key_env=api_key_env,
            thinking_disable={"chat_template_kwargs": {"enable_thinking": False}}
            if "qwen" in model.lower()
            else {},
            concurrency=4,
            gen_cap=4096,
            notes="ad-hoc profile",
        )

    # --- derived helpers -------------------------------------------------

    @property
    def base_root(self) -> str:
        """Gateway root (litellm-style): base_url minus /chat/completions."""
        return self.base_url.removesuffix("/chat/completions")

    @property
    def litellm_model(self) -> str:
        """litellm needs a provider prefix; it is stripped before the API call."""
        return f"openai/{self.model}"

    def env(self) -> dict:
        env = os.environ.copy()
        env["OPENAI_API_KEY"] = self.api_key
        env["OPENAI_API_BASE"] = self.base_url
        env["OPENAI_BASE_URL"] = self.base_url
        if self.ca_bundle:
            bundle = _merged_ca_bundle(self.ca_bundle)
            env["REQUESTS_CA_BUNDLE"] = bundle
            env["SSL_CERT_FILE"] = bundle
        if self.hf_token_env:
            tok = os.environ.get(self.hf_token_env)
            if tok:
                env["HF_TOKEN"] = tok
        return env


def _check_base_url(url: str, who: str) -> None:
    if not url.endswith("/chat/completions"):
        raise ConfigError(
            f"{who}: base_url must be the FULL chat-completions endpoint "
            f"(e.g. http://host:8000/v1/chat/completions), got {url}"
        )


def _merged_ca_bundle(ca_path: str) -> str:
    """certifi + the custom CA, as one trust store.

    SSL_CERT_FILE *replaces* the default trust store, so pointing it at a
    custom CA alone breaks verification of every other HTTPS endpoint
    (github, pypi, HF hub, ...). Merging keeps the custom gateway CA and
    the public web working at the same time.
    """
    import hashlib
    from pathlib import Path

    parts: list[bytes] = []
    try:
        import certifi
        parts.append(Path(certifi.where()).read_bytes())
    except Exception:
        pass  # no certifi: fall back to the custom CA only (old behavior)
    parts.append(Path(ca_path).read_bytes())
    digest = hashlib.sha256(b"".join(parts)).hexdigest()[:16]
    cache = ROOT / ".cache" / f"ca-{digest}.pem"
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(b"".join(parts))
    return str(cache)


def run_dir_for(profile: str, tier: str, timestamp: str | None = None) -> Path:
    ts = timestamp or time.strftime("%Y%m%d-%H%M%S")
    d = RESULTS_DIR / profile / tier / ts
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2) + "\n")


def read_json(path: Path):
    return json.loads(path.read_text())


def sh(cmd: list[str], cwd: Path | str, env: dict | None = None,
       log: Path | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
    """Run a command, streaming output to `log` (and return the result)."""
    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
    fh = open(log, "ab") if log else open(os.devnull, "ab")
    with fh:
        fh.write(("$ " + " ".join(cmd) + "\n").encode())
        fh.flush()
        return subprocess.run(
            cmd, cwd=cwd, env=env, stdout=fh, stderr=subprocess.STDOUT,
            text=False, timeout=timeout,
        )


def ensure_bin(path: Path) -> None:
    if not path.exists():
        raise ConfigError(f"missing {path} — run bin/setup.sh first")
