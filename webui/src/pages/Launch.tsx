import clsx from "clsx";
import { Check, KeyRound, Play, Server, ShieldAlert, Terminal } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { Badge, Button, Callout, Card, Empty, ErrorBox, Field, inputCls, PageHeader, Segmented, Spinner, Toggle } from "../components/ui";
import { api, q, useApi } from "../lib/api";
import { ENGINE_LABELS, runName } from "../lib/format";
import { useStore } from "../lib/store";
import type { Job, RunDetail } from "../lib/types";

const TIER_TEXT: Record<string, string> = {
  smoke: "Sanity check with small samples. Use it to confirm the endpoint, keys and engines work.",
  standard: "The quoted number: fixed sample sizes chosen to separate models.",
  full: "Larger samples and an extra τ²-bench domain, for tighter intervals.",
};

export default function Launch() {
  const { meta, runs, reloadRuns } = useStore();
  const [sp] = useSearchParams();
  const nav = useNavigate();
  const resumeId = sp.get("resume");
  const resume = runs?.find((r) => r.id === resumeId) ?? null;

  const [mode, setMode] = useState<"profile" | "adhoc">("profile");
  const [profile, setProfile] = useState<string>("");
  const [tier, setTier] = useState("smoke");
  const [reasoning, setReasoning] = useState<string>("");
  const [engines, setEngines] = useState<string[]>([]);
  const [offline, setOffline] = useState(false);
  const [noMeter, setNoMeter] = useState(false);
  const [scale, setScale] = useState("1");
  const [adhoc, setAdhoc] = useState({ base_url: "", model: "", api_key: "", label: "", reasoning_style: "" });
  const [showKey, setShowKey] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error | null>(null);

  useEffect(() => {
    if (!meta) return;
    if (!engines.length) setEngines(meta.engines);
    if (!profile && meta.profiles.length) setProfile((meta.profiles.find((p) => p.key_set && !p.error) ?? meta.profiles[0]).name);
  }, [meta]); // eslint-disable-line react-hooks/exhaustive-deps

  // Resume: restore exactly how the run was started. A run from a saved
  // profile resumes with that profile; an ad-hoc run (its "profile" is a name
  // made from the label, with no YAML behind it) gets its endpoint, model,
  // label and reasoning style back from run_config.json.
  const resumeRun = useApi<RunDetail>(resumeId ? `/api/run?${q({ id: resumeId })}` : null);
  const resumeAdhoc = !!resume && !!meta && !meta.profiles.some((p) => p.name === resume.profile && !p.error);
  useEffect(() => {
    if (!resume || !meta) return;
    setTier(resume.tier);
    setReasoning(resume.reasoning_level);
    if (!resumeAdhoc) {
      setMode("profile");
      setProfile(resume.profile);
      return;
    }
    const cfg = (resumeRun.data?.config ?? {}) as Record<string, unknown>;
    const str = (k: string) => (typeof cfg[k] === "string" ? (cfg[k] as string) : "");
    const style = str("reasoning_style") || (str("reasoning").match(/\((\w+)\)/)?.[1] ?? "");
    setMode("adhoc");
    // keep a key already typed while the run's details were loading
    setAdhoc((cur) => ({
      base_url: str("base_url"),
      model: str("model") || resume.model || "",
      label: str("label") || resume.label,
      api_key: cur.api_key,
      reasoning_style: ["qwen", "openai", "none"].includes(style) ? style : "",
    }));
  }, [resume?.id, resumeAdhoc, resumeRun.data, meta]); // eslint-disable-line react-hooks/exhaustive-deps
  // keys are never saved: a different run to resume starts with an empty key
  useEffect(() => setAdhoc((cur) => ({ ...cur, api_key: "" })), [resumeId]);

  const prof = meta?.profiles.find((p) => p.name === profile);
  const levels = mode === "profile" ? prof?.reasoning_levels ?? [] : adhoc.reasoning_style === "openai" ? ["minimal", "low", "medium", "high"] : adhoc.reasoning_style === "none" ? ["off"] : ["off", "on"];
  const level = reasoning && levels.includes(reasoning) ? reasoning : mode === "profile" ? prof?.reasoning_default ?? levels[0] ?? "" : levels[0] ?? "";

  const req = useMemo(() => {
    const r: Record<string, unknown> = { mode, tier, reasoning: level || undefined };
    if (mode === "profile") r.profile = profile;
    else Object.assign(r, adhoc, { api_key: adhoc.api_key.trim() || undefined, reasoning_style: adhoc.reasoning_style || undefined });
    if (meta && engines.length < meta.engines.length) r.only = engines;
    if (offline) r.offline = true;
    if (noMeter) r.no_meter = true;
    if (scale && scale !== "1") r.timeout_scale = Number(scale);
    if (resume) r.run_dir = resume.id;
    return r;
  }, [mode, tier, level, profile, adhoc, engines, offline, noMeter, scale, resume, meta]);

  const cli = useMemo(() => {
    const a = ["bin/run"];
    if (mode === "profile") a.push("--profile", profile);
    else {
      a.push("--base-url", adhoc.base_url || "URL", "--model", adhoc.model || "MODEL");
      // the CLI reads a key from an env var; never echo the key itself
      if (adhoc.api_key.trim()) a.push("--api-key-env", "MY_MODEL_API_KEY");
      if (adhoc.label) a.push("--label", JSON.stringify(adhoc.label));
      if (adhoc.reasoning_style) a.push("--reasoning-style", adhoc.reasoning_style);
    }
    a.push("--tier", tier);
    if (level) a.push("--reasoning", level);
    if (meta && engines.length < meta.engines.length) a.push("--only", engines.join(","));
    if (resume) a.push("--run-dir", `results/${resume.id}`);
    if (offline) a.push("--offline");
    if (noMeter) a.push("--no-meter");
    if (scale && scale !== "1") a.push("--timeout-scale", scale);
    return a.join(" ");
  }, [mode, profile, adhoc.base_url, adhoc.model, !!adhoc.api_key.trim(), adhoc.label, adhoc.reasoning_style, tier, level, engines, resume, offline, noMeter, scale, meta]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!meta) return <Spinner />;
  if (meta.read_only)
    return (
      <>
        <PageHeader title="New run" />
        <Empty icon={<ShieldAlert size={28} />} title="Read-only mode">This web UI was started with <code>--read-only</code>. Start runs with <code>bin/run</code>, or restart the UI without that flag.</Empty>
      </>
    );

  const canSubmit = engines.length > 0 && (mode === "profile" ? !!prof && !prof.error && prof.key_set : adhoc.base_url && adhoc.model);

  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      const j = await api.post<Job>("/api/jobs", req);
      reloadRuns();
      nav(`/jobs/${j.id}`);
    } catch (e) {
      setErr(e as Error);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader title={resume ? "Resume run" : "New run"} subtitle={resume ? `Adds to ${runName(resume)} (${resume.tier}). Finished tasks are kept; only what is missing runs.` : "The same pipeline as bin/run, queued on this host. Results appear on the leaderboard once scored."} />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-6">
          <Card title="Model" actions={!resume && <Segmented size="sm" value={mode} onChange={setMode} options={[{ value: "profile", label: "Profile" }, { value: "adhoc", label: "Ad-hoc endpoint" }]} />}>
            {mode === "profile" ? (
              meta.profiles.length ? (
                <div className="grid gap-2.5 sm:grid-cols-2">
                  {meta.profiles.map((p) => {
                    const on = p.name === profile;
                    return (
                      <button key={p.name} disabled={!!resume} onClick={() => { setProfile(p.name); setReasoning(""); }}
                        className={clsx("relative rounded-xl border p-4 text-left transition-colors disabled:cursor-default", on ? "border-accent bg-accent-soft/50 ring-1 ring-accent" : "border-line hover:border-line-strong", resume && !on && "opacity-40")}>
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="truncate text-[13px] font-semibold text-ink">{p.label}</div>
                            <div className="truncate font-mono text-[11px] text-ink-3">{p.model ?? p.name}</div>
                          </div>
                          {on && <Check size={15} className="shrink-0 text-accent" />}
                        </div>
                        <div className="mt-2 flex flex-wrap gap-1">
                          {p.error ? <Badge tone="bad">invalid profile</Badge> : p.key_set ? <Badge tone="good"><KeyRound size={10} />key set</Badge> : <Badge tone="warn"><KeyRound size={10} />{p.api_key_env ?? "key"} not set</Badge>}
                          {p.reasoning_style && p.reasoning_style !== "none" && <Badge>{p.reasoning_style} reasoning</Badge>}
                        </div>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <div className="text-sm text-ink-2">No profiles in <code>profiles/</code>. Copy <code>profiles/example.yaml</code>, or use an ad-hoc endpoint.</div>
              )
            ) : (
              <div className="grid gap-4 sm:grid-cols-2">
                {resume && (
                  <p className="text-[13px] text-ink-2 sm:col-span-2">
                    This run used an ad-hoc endpoint. Its endpoint, model and name are restored and fixed. Enter its API key again if the endpoint needs one; keys are not saved.
                  </p>
                )}
                <div className="sm:col-span-2">
                  <Field label="Chat-completions URL" hint="The full URL, ending in /chat/completions.">
                    <input className={clsx(inputCls, resume && "opacity-60")} readOnly={!!resume} placeholder="http://10.0.0.5:8000/v1/chat/completions" value={adhoc.base_url} onChange={(e) => setAdhoc({ ...adhoc, base_url: e.target.value })} />
                  </Field>
                </div>
                <Field label="Model id"><input className={clsx(inputCls, resume && "opacity-60")} readOnly={!!resume} placeholder="my-model" value={adhoc.model} onChange={(e) => setAdhoc({ ...adhoc, model: e.target.value })} /></Field>
                <Field label="Display name" hint={resume ? "Fixed: it names the run being resumed." : "Defaults to the model id."}><input className={clsx(inputCls, resume && "opacity-60")} readOnly={!!resume} value={adhoc.label} onChange={(e) => setAdhoc({ ...adhoc, label: e.target.value })} /></Field>
                <Field label="API key" hint="Leave blank for an endpoint that needs no key. Passed to this run only; never saved to disk.">
                  <div className="relative">
                    <input className={clsx(inputCls, "pr-14 font-mono")} type={showKey ? "text" : "password"} autoComplete="off" spellCheck={false} placeholder="none" value={adhoc.api_key} onChange={(e) => setAdhoc({ ...adhoc, api_key: e.target.value })} />
                    <button type="button" onClick={() => setShowKey(!showKey)} className="absolute inset-y-0 right-0 px-3 text-xs text-ink-2 hover:text-ink">{showKey ? "Hide" : "Show"}</button>
                  </div>
                </Field>
                <Field label="Reasoning style">
                  <select className={clsx(inputCls, resume && "opacity-60")} disabled={!!resume} value={adhoc.reasoning_style} onChange={(e) => { setAdhoc({ ...adhoc, reasoning_style: e.target.value }); setReasoning(""); }}>
                    <option value="">auto (qwen if the id contains "qwen")</option>
                    <option value="qwen">qwen (enable_thinking)</option>
                    <option value="openai">openai (reasoning_effort)</option>
                    <option value="none">none</option>
                  </select>
                </Field>
              </div>
            )}
          </Card>

          <Card title="Tier">
            <div className="grid gap-2.5 md:grid-cols-3">
              {meta.tier_order.map((t) => {
                const d = meta.tiers[t];
                const on = t === tier;
                const lmN = d.lm.reduce((s, x) => s + (x.limit ?? 0), 0);
                const tauN = Object.values(d.tau3).reduce((a, b) => a + b, 0);
                return (
                  <button key={t} disabled={!!resume} onClick={() => setTier(t)} className={clsx("rounded-xl border p-4 text-left transition-colors", on ? "border-accent ring-1 ring-accent" : "border-line hover:border-line-strong", resume && !on && "opacity-40")}>
                    <div className="flex items-center justify-between">
                      <span className="text-[13px] font-semibold capitalize">{t}</span>
                      {on && <Check size={15} className="text-accent" />}
                    </div>
                    <p className="mt-1 text-xs text-ink-2">{TIER_TEXT[t] ?? ""}</p>
                    <ul className="tnum mt-2.5 space-y-0.5 text-[11px] text-ink-3">
                      <li>{d.lm.length} knowledge tasks{lmN ? ` (≥${lmN.toLocaleString()} questions)` : ""}</li>
                      <li>{d.swebench ?? 0} SWE-bench, {tauN} τ², {d.terminal_bench} Terminal-Bench</li>
                    </ul>
                  </button>
                );
              })}
            </div>
          </Card>

          <Card title="Options">
            <div className="space-y-5">
              <div>
                <div className="mb-1.5 text-[13px] font-medium">Reasoning level</div>
                {levels.length ? (
                  <Segmented value={level} onChange={setReasoning} options={levels.map((l) => ({ value: l, label: l, disabled: !!resume && l !== resume.reasoning_level }))} />
                ) : (
                  <span className="text-xs text-ink-3">Profile has no reasoning levels.</span>
                )}
                <p className="mt-1 text-xs text-ink-3">Scores at different reasoning levels are not directly comparable; each level gets its own run.</p>
              </div>
              <div>
                <div className="mb-1.5 text-[13px] font-medium">Engines</div>
                <div className="flex flex-wrap gap-2">
                  {meta.engines.map((e) => {
                    const on = engines.includes(e);
                    return (
                      <button key={e} onClick={() => setEngines(on ? engines.filter((x) => x !== e) : meta.engines.filter((x) => x === e || engines.includes(x)))}
                        className={clsx("flex items-center gap-2 rounded-full border px-4 py-2 text-[14px] font-medium transition-colors", on ? "border-accent bg-accent-soft text-accent-strong" : "border-line text-ink-2 hover:border-line-strong")}>
                        <span className={clsx("grid h-3.5 w-3.5 place-items-center rounded-sm border", on ? "border-accent bg-accent text-accent-ink" : "border-line-strong")}>{on && <Check size={10} strokeWidth={3} />}</span>
                        {ENGINE_LABELS[e] ?? e}
                      </button>
                    );
                  })}
                </div>
                <p className="mt-1 text-xs text-ink-3">SWE-bench and Terminal-Bench need Docker. Skipped components show as missing in the indexes.</p>
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <Toggle checked={offline} onChange={setOffline} label="Offline" hint="Use only cached datasets (run bin/prefetch first)." />
                <Toggle checked={noMeter} onChange={setNoMeter} label="Skip the meter" hint="Call the endpoint directly; no token or latency data." />
                <Field label="Time-limit scale" hint="Multiply every engine time limit, e.g. 3 for a slow endpoint.">
                  <input type="number" min={0.1} max={50} step={0.5} className={clsx(inputCls, "w-32")} value={scale} onChange={(e) => setScale(e.target.value)} />
                </Field>
              </div>
            </div>
          </Card>
        </div>

        <div className="space-y-4 lg:sticky lg:top-20 lg:self-start">
          <Card title="Summary">
            <dl className="space-y-2 text-[13px]">
              <Row k="Model" v={mode === "profile" ? prof?.label ?? "-" : adhoc.label || adhoc.model || "-"} />
              <Row k="Tier" v={<span className="capitalize">{tier}</span>} />
              <Row k="Reasoning" v={level || "-"} />
              <Row k="Engines" v={engines.length === meta.engines.length ? "all" : engines.join(", ") || "none"} />
              {resume && <Row k="Resumes" v={<span className="font-mono text-[11px]">{resume.id.split("/").pop()}</span>} />}
            </dl>
            <div className="mt-5 rounded-xl bg-surface-2 p-3">
              <div className="mb-1 flex items-center gap-1 text-[11px] text-ink-3"><Terminal size={11} /> Same as</div>
              <code className="block break-all font-mono text-[11px] leading-relaxed text-ink-2">{cli}</code>
            </div>
            <ErrorBox error={err} />
            <Button variant="primary" className="mt-5 w-full" disabled={!canSubmit || busy} onClick={submit} icon={<Play size={14} />}>
              {busy ? "Starting…" : resume ? "Resume run" : meta.max_parallel > 1 ? "Queue run" : "Start run"}
            </Button>
            {mode === "profile" && prof && !prof.key_set && !prof.error && (
              <p className="mt-2 text-xs text-warn">Set {prof.api_key_env} in the environment that runs the web UI, then restart it.</p>
            )}
            <p className="mt-3 text-center text-xs text-ink-3">Runs one at a time{meta.max_parallel > 1 ? ` (up to ${meta.max_parallel} in parallel)` : ""}; extra runs queue. Watch them on <Link className="text-accent hover:underline" to="/monitor">Monitor</Link>.</p>
          </Card>
          <Callout>
            <span className="flex items-center gap-1 font-semibold"><Server size={13} /> Use a disposable host.</span>
            HumanEval runs model-written code and the agent benchmarks run in Docker containers.
          </Callout>
        </div>
      </div>
    </>
  );
}

function Row({ k, v }: { k: string; v: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <dt className="text-ink-3">{k}</dt>
      <dd className="truncate text-right font-medium text-ink">{v}</dd>
    </div>
  );
}
