import type { RunStatus, RunSummary } from "./types";

export const fmt = (x: number | null | undefined, nd = 1) =>
  x === null || x === undefined || Number.isNaN(x) ? "-" : x.toFixed(nd);

export const pct = (x: number | null | undefined, nd = 1) =>
  x === null || x === undefined ? "-" : `${(x * 100).toFixed(nd)}%`;

export function compact(n: number | null | undefined): string {
  if (n === null || n === undefined) return "-";
  const a = Math.abs(n);
  if (a >= 1e9) return `${(n / 1e9).toFixed(a >= 1e10 ? 0 : 1)}B`;
  if (a >= 1e6) return `${(n / 1e6).toFixed(a >= 1e7 ? 0 : 1)}M`;
  if (a >= 1e3) return `${(n / 1e3).toFixed(a >= 1e4 ? 0 : 1)}k`;
  return String(Math.round(n));
}

export function duration(s: number | null | undefined): string {
  if (s === null || s === undefined) return "-";
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`;
  const h = Math.floor(s / 3600);
  return `${h}h ${Math.round((s % 3600) / 60)}m`;
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function shortDate(iso: string | null | undefined): string {
  if (!iso) return "-";
  const d = new Date(iso);
  return d.toLocaleDateString(undefined, { day: "numeric", month: "short" });
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return "-";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const d = Math.floor(s / 86400);
  return d < 30 ? `${d} d ago` : when(iso);
}

/** "Model (reasoning)" display name, like leaderboards show reasoning variants. */
export function runName(r: Pick<RunSummary, "label" | "reasoning_level">): string {
  return r.reasoning_level && r.reasoning_level !== "off" ? `${r.label} (${r.reasoning_level})` : r.label;
}

/** Key for "the same model setup" across runs. */
export const variantKey = (r: Pick<RunSummary, "profile" | "reasoning_level" | "tier">) =>
  `${r.profile}|${r.reasoning_level}|${r.tier}`;

export const isActive = (s: RunStatus["state"]) => s === "running" || s === "stale";

export const BENCH_LABELS: Record<string, string> = {
  aime24: "AIME 2024",
  aime25: "AIME 2025",
  minerva_math: "MATH (Minerva)",
  gpqa_diamond_cot_n_shot: "GPQA Diamond",
  bbh_fewshot: "BIG-Bench Hard",
  humaneval_plus: "HumanEval+",
  humaneval: "HumanEval",
  leaderboard_instruction_following: "IFEval",
  longbench_hotpotqa: "LongBench HotpotQA",
  longbench_2wikimqa: "LongBench 2WikiMQA",
  mmlu_pro_business: "MMLU-Pro Business",
  mmlu_pro_law: "MMLU-Pro Law",
  mmlu_pro_health: "MMLU-Pro Health",
  mmlu_pro_engineering: "MMLU-Pro Engineering",
  mmlu_pro_computer_science: "MMLU-Pro CS",
  mmlu_pro_economics: "MMLU-Pro Economics",
  abstention: "Abstention",
  swebench: "SWE-bench Lite",
  tau3: "τ²-bench",
  terminal_bench: "Terminal-Bench",
};
export const benchLabel = (k: string) => BENCH_LABELS[k] ?? k;

export const ENGINE_LABELS: Record<string, string> = {
  lm: "Knowledge & reasoning",
  swe: "SWE-bench",
  tau3: "τ²-bench",
  terminal: "Terminal-Bench",
};

export const SERIES = ["var(--s1)", "var(--s2)", "var(--s3)", "var(--s4)", "var(--s5)", "var(--s6)", "var(--s7)", "var(--s8)"];
export const SEQ = ["var(--q100)", "var(--q200)", "var(--q300)", "var(--q400)", "var(--q500)", "var(--q600)", "var(--q700)", "var(--q800)"];

/** Heat tint for a 0-100 score: one hue (the accent) whose strength grows
 * with the value, so every heat cell in the app reads the same way. */
export function seqColor(score: number | null | undefined): { bg: string; fg: string } {
  if (score === null || score === undefined) return { bg: "transparent", fg: "var(--ink-3)" };
  const v = Math.max(0, Math.min(100, score));
  return { bg: `color-mix(in srgb, var(--accent) ${Math.round(3 + v * 0.42)}%, transparent)`, fg: "var(--ink)" };
}
