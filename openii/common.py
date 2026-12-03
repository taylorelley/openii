"""Shared plumbing: profiles, run dirs, subprocess helpers."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent  # repo root
PROFILES_DIR = ROOT / "profiles"
# OPENII_RESULTS_DIR: set by the web UI for runs it starts with --results
RESULTS_DIR = Path(os.environ.get("OPENII_RESULTS_DIR") or ROOT / "results").resolve()
TASKS_DIR = ROOT / "openii" / "tasks"


class ConfigError(RuntimeError):
    pass


# Per-step wall-clock limits (seconds). A hung engine is killed (whole
# process group) and reported as failed; the rest of the run continues.
DEFAULT_TIMEOUTS = {
    "lm_task": 4 * 3600,       # one lm-eval task
    "tau3_domain": 8 * 3600,   # one tau2 domain
    "swe_agent": 24 * 3600,    # the whole SWE-bench agent batch
    "swe_eval": 8 * 3600,      # swebench docker evaluation
    "terminal": 8 * 3600,      # the Terminal-Bench run
}


def _check_timeouts(d: dict, who: str) -> dict:
    bad = set(d) - set(DEFAULT_TIMEOUTS)
    if bad:
        raise ConfigError(f"profile '{who}': unknown timeouts {sorted(bad)} "
                          f"(have: {sorted(DEFAULT_TIMEOUTS)})")
    return {k: float(v) for k, v in d.items()}


REASONING_LEVELS = ("off", "on", "minimal", "low", "medium", "high")

# Request-body fields per reasoning level, by server convention. Fields are
# sent at the top level of the chat-completions body (lm-eval merges them into
# the payload; litellm-based engines send them as `extra_body`).
_QWEN = {
    "off": {"chat_template_kwargs": {"enable_thinking": False}},
    "on": {"chat_template_kwargs": {"enable_thinking": True}},
}
_OPENAI = {lvl: {"reasoning_effort": lvl} for lvl in ("minimal", "low", "medium", "high")}
_OPENAI["on"] = {"reasoning_effort": "medium"}
REASONING_STYLES: dict[str, dict[str, dict]] = {
    "qwen": _QWEN,            # vLLM/SGLang chat_template_kwargs.enable_thinking (on/off only)
    "openai": _OPENAI,        # reasoning_effort (OpenAI o-series, gpt-oss on vLLM)
    "none": {"off": {}},      # no reasoning controls: send nothing
}


def _level_name(v) -> str:
    """YAML 1.1 reads bare off/on as booleans; map them back to level names."""
    if v is True:
        return "on"
    if v is False:
        return "off"
    return str(v).lower()


@dataclass
class Reasoning:
    """How to switch a model's reasoning ("thinking") on/off or set its level.

    style:   qwen | openai | none | custom
    level:   the level this run uses (off | on | minimal | low | medium | high)
    levels:  custom style only: {level: {request-body fields}}
    max_tokens: generation budget for every lm task when reasoning is on
             (thinking tokens count against max_tokens, so task defaults of
             128-1024 tokens would truncate the answer)
    think_end_token: set (e.g. "</think>") when the server returns the
             thinking inline in `content` instead of a separate field
    """

    style: str = "none"
    level: str = "off"
    levels: dict = field(default_factory=dict)
    max_tokens: int = 16384
    think_end_token: str | None = None

    def table(self) -> dict[str, dict]:
        if self.style == "custom":
            return self.levels
        if self.style not in REASONING_STYLES:
            raise ConfigError(
                f"reasoning.style must be one of {sorted(REASONING_STYLES) + ['custom']}, "
                f"got {self.style!r}"
            )
        return REASONING_STYLES[self.style]

    def validate(self) -> None:
        if self.level not in REASONING_LEVELS:
            raise ConfigError(
                f"reasoning level must be one of {list(REASONING_LEVELS)}, got {self.level!r}"
            )
        table = self.table()
        if self.level not in table:
            raise ConfigError(
                f"reasoning style {self.style!r} has no level {self.level!r} "
                f"(supported: {sorted(table)})"
            )

    @property
    def on(self) -> bool:
        return self.level != "off"

    def extra(self, level: str | None = None) -> dict:
        """Request-body fields for `level` (default: this run's level)."""
        return dict(self.table()[level or self.level])

    def aux_extra(self) -> dict:
        """Fields for helper roles (tau2 user simulator, judges): reasoning off
        where the style supports it, so only the model under test varies."""
        return self.extra("off") if "off" in self.table() else {}

    def describe(self) -> str:
        return f"{self.level} ({self.style})"

    @classmethod
    def from_profile(cls, d: dict) -> Reasoning:
        r = d.get("reasoning")
        if r is None:
            # legacy profiles: `thinking_disable: {...}` = custom style, off only
            td = d.get("thinking_disable") or {}
            return cls(style="custom", level="off", levels={"off": td}) if td else cls()
        if not isinstance(r, dict):
            raise ConfigError("reasoning: must be a mapping (see profiles/example.yaml)")
        style = r.get("style", "none")
        default = r.get("default", "off" if style != "openai" else "medium")
        return cls(
            style=style,
            level=_level_name(default),
            levels={_level_name(k): v or {} for k, v in (r.get("levels") or {}).items()},
            max_tokens=int(r.get("max_tokens", 16384)),
            think_end_token=r.get("think_end_token"),
        )


NO_KEY = "EMPTY"  # sent as the API key to an endpoint that needs none


@dataclass
class Profile:
    name: str
    label: str
    base_url: str  # FULL chat-completions URL
    model: str
    api_key: str = ""
    api_key_env: str | None = None
    ca_bundle: str | None = None
    reasoning: Reasoning = field(default_factory=Reasoning)
    concurrency: int = 4
    gen_cap: int | None = None  # clamp max_gen_toks for cap_gen tasks (API timeout)
    hf_token_env: str | None = None  # env var with an HF token (gated datasets: GPQA)
    notes: str = ""
    timeouts: dict = field(default_factory=dict)  # seconds, overrides DEFAULT_TIMEOUTS
    timeout_scale: float = 1.0  # CLI --timeout-scale
    offline: bool = False  # CLI --offline: HuggingFace data from the local cache only

    @classmethod
    def load(cls, name: str) -> Profile:
        p = PROFILES_DIR / f"{name}.yaml"
        if not p.exists():
            available = sorted(q.stem for q in PROFILES_DIR.glob("*.yaml"))
            raise ConfigError(
                f"profile '{name}' not found in {PROFILES_DIR} (have: {available})"
            )
        d = yaml.safe_load(p.read_text())
        prof = cls(
            name=d.get("name", name),
            label=d.get("label", d.get("name", name)),
            base_url=d["base_url"].rstrip("/"),
            model=d["model"],
            api_key=d.get("api_key", ""),
            api_key_env=d.get("api_key_env"),
            # OPENII_CA_BUNDLE (set by the container entrypoint) wins: the
            # profile's path is usually a host path
            ca_bundle=os.environ.get("OPENII_CA_BUNDLE") or d.get("ca_bundle"),
            reasoning=Reasoning.from_profile(d),
            concurrency=int(d.get("concurrency", 4)),
            gen_cap=int(d["gen_cap"]) if d.get("gen_cap") else None,
            hf_token_env=d.get("hf_token_env"),
            notes=d.get("notes", ""),
            timeouts=_check_timeouts(d.get("timeouts") or {}, name),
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
        _check_model(prof.model, f"profile '{name}'")
        prof.reasoning.validate()
        return prof

    @classmethod
    def adhoc(
        cls, label: str, base_url: str, model: str, api_key_env: str | None,
        reasoning_style: str | None = None, ca_bundle: str | None = None,
    ) -> Profile:
        _check_base_url(base_url.rstrip("/"), "ad-hoc run")
        _check_model(model, "ad-hoc run")
        # no --api-key-env: an unprotected endpoint, no key at all
        key = os.environ.get(api_key_env, "") if api_key_env else ""
        if api_key_env and not key:
            raise ConfigError(f"ad-hoc run: env var {api_key_env} (--api-key-env) is not set")
        style = reasoning_style or ("qwen" if "qwen" in model.lower() else "none")
        prof = cls(
            name=_safe_name(label),
            label=label,
            base_url=base_url.rstrip("/"),
            model=model,
            api_key=key,
            api_key_env=api_key_env,
            ca_bundle=os.environ.get("OPENII_CA_BUNDLE") or ca_bundle,
            reasoning=Reasoning(style=style, level="medium" if style == "openai" else "off"),
            concurrency=4,
            gen_cap=4096,
            notes="ad-hoc profile",
        )
        prof.reasoning.validate()
        return prof

    def timeout(self, key: str) -> float:
        """Wall-clock limit in seconds for one engine step. Defaults double
        when reasoning is on (much longer generations)."""
        base = self.timeouts.get(key)
        if base is None:
            base = DEFAULT_TIMEOUTS[key] * (2 if self.reasoning.on else 1)
        return float(base) * self.timeout_scale

    def with_reasoning(self, level: str | None) -> Profile:
        """Override the reasoning level (CLI --reasoning)."""
        if level:
            self.reasoning.level = level
            self.reasoning.validate()
        return self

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
        # OpenAI-style clients refuse an empty key; an unprotected endpoint
        # ignores the placeholder (the vLLM convention)
        env["OPENAI_API_KEY"] = self.api_key or NO_KEY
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
        with_saved_hf_token(env)
        if self.offline:
            for k in ("HF_HUB_OFFLINE", "HF_DATASETS_OFFLINE", "HF_EVALUATE_OFFLINE",
                      "TRANSFORMERS_OFFLINE"):
                env[k] = "1"
        # local hops (the OpenII meter) must never go through an HTTP proxy
        for k in ("NO_PROXY", "no_proxy"):
            have = [h for h in env.get(k, "").split(",") if h]
            env[k] = ",".join(dict.fromkeys(have + ["127.0.0.1", "localhost"]))
        return env

    def via(self, base_url: str) -> Profile:
        """A copy of this profile pointed at another chat-completions URL
        (the meter); everything else, including the CA bundle, is kept."""
        import copy
        p = copy.copy(self)
        p.base_url = base_url
        return p


def saved_hf_token() -> str | None:
    """The token saved by bin/setup.sh (or `hf auth login`), read from the
    Hugging Face hub's standard location. None when there is none."""
    def expand(p: str) -> str:
        return os.path.expandvars(os.path.expanduser(p))

    # same resolution as huggingface_hub.constants (HF_TOKEN_PATH, else
    # HF_HOME/token, HF_HOME defaulting to $XDG_CACHE_HOME/huggingface)
    hf_home = expand(os.environ.get("HF_HOME") or os.path.join(
        os.environ.get("XDG_CACHE_HOME") or os.path.join("~", ".cache"), "huggingface"))
    path = expand(os.environ.get("HF_TOKEN_PATH") or os.path.join(hf_home, "token"))
    try:
        tok = Path(path).read_text().strip()
    except OSError:
        return None
    return tok or None


def with_saved_hf_token(env: dict) -> dict:
    """Pass a saved HF token to the engines as HF_TOKEN when none is set.
    Needed because the lm-eval sandbox (Docker) gets its own HF_HOME, where
    the hub would not find the saved token by itself. Gated datasets (GPQA)
    need it."""
    if not env.get("HF_TOKEN") and (tok := saved_hf_token()):
        env["HF_TOKEN"] = tok
    return env


def _safe_name(s: str) -> str:
    """A label made safe for use as a results directory name."""
    import re
    return re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-") or "adhoc"


def _check_model(model: str, who: str) -> None:
    """The model id is what the server calls the model, not its address. A
    URL here is a common slip in the web UI form; it ends up in result file
    names and is wrong for any server that routes on the model name."""
    if re.match(r"^[a-z][a-z0-9+.-]*://", model.strip(), re.I):
        raise ConfigError(
            f"{who}: model must be the model id the server expects (e.g. "
            f"qwen3-32b; GET <base>/v1/models lists them), not a URL: {model}"
        )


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
    # Start from the trust store already in force (the container entrypoint
    # sets one that includes the Docker-in-Docker CA), else certifi.
    base = os.environ.get("SSL_CERT_FILE") or os.environ.get("REQUESTS_CA_BUNDLE")
    if base and Path(base).is_file():
        parts.append(Path(base).read_bytes())
    else:
        try:
            import certifi
            parts.append(Path(certifi.where()).read_bytes())
        except Exception:
            pass  # no certifi: fall back to the custom CA only
    parts.append(Path(ca_path).read_bytes())
    digest = hashlib.sha256(b"".join(parts)).hexdigest()[:16]
    cache = ROOT / ".cache" / f"ca-{digest}.pem"
    if not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(b"".join(parts))
    return str(cache)


def run_dir_for(profile: str, tier: str, reasoning: str = "off",
                timestamp: str | None = None) -> Path:
    ts = timestamp or time.strftime("%Y%m%d-%H%M%S")
    d = RESULTS_DIR / profile / tier / f"{ts}_reasoning-{reasoning}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def write_json(path: Path, obj) -> None:
    """Write atomically (temp file + rename), so a reader polling the run
    dir (the web UI) never sees a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(obj, indent=2) + "\n")
    os.replace(tmp, path)


def read_json(path: Path):
    return json.loads(path.read_text())


TIMEOUT_RC = 124  # same convention as coreutils `timeout`


def sh(cmd: list[str], cwd: Path | str, env: dict | None = None,
       log: Path | None = None, timeout: float | None = None) -> subprocess.CompletedProcess:
    """Run a command, streaming output to `log` (and return the result).

    On timeout the command's whole process group is terminated (then killed
    after a grace period), so helpers it spawned do not linger, and the
    result has returncode TIMEOUT_RC. Containers started through a Docker
    daemon are not children of the process; engines remove those themselves.
    """
    import signal

    if log is not None:
        log.parent.mkdir(parents=True, exist_ok=True)
    fh = open(log, "ab") if log else open(os.devnull, "ab")
    with fh:
        fh.write(("$ " + " ".join(cmd) + "\n").encode())
        fh.flush()
        proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=fh,
                                stderr=subprocess.STDOUT, start_new_session=True)
        try:
            rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            fh.write(f"\n[openii] TIMEOUT after {timeout:.0f}s: terminating\n".encode())
            fh.flush()
            for sig, grace in ((signal.SIGTERM, 30), (signal.SIGKILL, 10)):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    break
                try:
                    proc.wait(timeout=grace)
                    break
                except subprocess.TimeoutExpired:
                    continue
            rc = TIMEOUT_RC
        except BaseException:
            os.killpg(proc.pid, signal.SIGKILL)  # e.g. Ctrl-C: take the tree down too
            raise
        return subprocess.CompletedProcess(cmd, rc)


def timeout_msg(r: subprocess.CompletedProcess, limit: float) -> str:
    return (f"timed out after {limit / 3600:.1f} h" if r.returncode == TIMEOUT_RC
            else f"rc={r.returncode}")


def ensure_bin(path: Path) -> None:
    if not path.exists():
        raise ConfigError(f"missing {path} — run bin/setup.sh first")
