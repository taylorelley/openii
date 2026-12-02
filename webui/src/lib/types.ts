export type CI = [number, number] | null;

export interface Usage {
  requests: number;
  errors: number;
  input_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
  no_usage?: number;
  wall_seconds?: number;
  latency_mean_s?: number | null;
  latency_p50_s?: number | null;
  latency_p95_s?: number | null;
}

export interface EngineProgress { done: number; total: number; failed: boolean; finished: boolean }

export interface RunStatus {
  state: "running" | "stale" | "done" | "done_with_errors" | "cancelled" | "incomplete" | "error";
  heartbeat_age_s?: number | null;
  started_utc?: string | null;
  finished_utc?: string | null;
  engines_failed?: Record<string, string>;
  progress?: Record<string, EngineProgress>;
  fraction?: number | null;
  current?: { engine: string | null; step: { log: string; name: string; updated_s_ago: number } | null } | null;
  live_usage?: Record<string, Usage> | null;
}

export interface IndexScore {
  label: string;
  score: number | null;
  score_ci: CI;
  n_components: number;
  n_components_total?: number;
}

export interface BenchSummary {
  accuracy: number;
  score: number;
  n: number | null;
  stderr: number | null;
  engine: string | null;
}

export interface RunSummary {
  id: string;
  profile: string;
  label: string;
  model: string | null;
  tier: string;
  reasoning: string;
  reasoning_level: string;
  started: string;
  engines: string[];
  status: RunStatus;
  intelligence_index: number | null;
  intelligence_index_ci: CI;
  intelligence_index_components?: string;
  indices: Record<string, IndexScore>;
  benchmarks: Record<string, BenchSummary>;
  usage: (Usage & { latency_p50_s: number | null }) | null;
  error?: string;
}

export interface Health { n: number; null: number; empty: number; unparsed: number }

export interface FullBench extends BenchSummary {
  accuracy_ci: CI;
  score_ci: CI;
  floor: number;
  health?: Health | null;
}

export interface RunDetail extends RunSummary {
  config: Record<string, unknown>;
  scores: {
    generated_utc: string;
    score_mode: string;
    ci: string;
    benchmarks: Record<string, FullBench>;
    missing: Record<string, string[]>;
    usage: Record<string, Usage> | null;
    intelligence_index_label: string;
  };
  report_md: string | null;
  logs: { path: string; size: number; mtime: number }[];
}

export interface Profile {
  name: string;
  label: string;
  model?: string;
  reasoning_style?: string;
  reasoning_default?: string;
  reasoning_levels?: string[];
  api_key_env?: string;
  key_set?: boolean;
  notes?: string;
  error?: string;
}

export interface Meta {
  read_only: boolean;
  auth: boolean;
  engines: string[];
  reasoning_levels: string[];
  tiers: Record<string, { lm: { task: string; limit: number | null }[]; swebench: number | null; tau3: Record<string, number>; terminal_bench: number }>;
  tier_order: string[];
  profiles: Profile[];
  weights: {
    intelligence_index: { label: string; components: { name: string; benchmarks: string[]; aa_component?: string }[] };
    indices: Record<string, { label: string; components: { name: string; weight: number; benchmarks: string[]; aa_component?: string }[] }>;
  };
  max_parallel: number;
}

export interface Job {
  id: string;
  state: "queued" | "running" | "cancelling" | "done" | "done_with_errors" | "failed" | "cancelled" | "detached";
  request: Record<string, unknown> & { tier: string; profile?: string; label?: string; model?: string };
  argv: string[];
  created_utc: string;
  started_utc: string | null;
  finished_utc: string | null;
  returncode: number | null;
  run_id: string | null;
  note?: string;
  error?: string;
}

export interface CompareCell { value: number | null; diff: number | null; significant: boolean | null; n?: number | null; stderr?: number | null; score?: number }
export interface CompareRow { key: string; label: string; cells: CompareCell[] }
export interface Compare { runs: RunSummary[]; indexes: CompareRow[]; benchmarks: CompareRow[]; warnings: string[] }

export interface LogChunk { text: string; offset: number; start: number; truncated: boolean }
