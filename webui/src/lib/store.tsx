import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { useApi } from "./api";
import { isActive } from "./format";
import type { Meta, RunSummary } from "./types";

interface Store {
  meta: Meta | null;
  runs: RunSummary[] | null;
  runsError: Error | null;
  metaError: Error | null;
  reloadRuns: () => void;
  reloadMeta: () => void;
  selected: string[];
  toggleSelected: (id: string) => void;
  setSelected: (ids: string[]) => void;
}

const Ctx = createContext<Store | null>(null);
export const MAX_COMPARE = 6;

function loadSel(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem("openii-compare") || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string").slice(0, MAX_COMPARE) : [];
  } catch {
    return [];
  }
}

export function StoreProvider({ children }: { children: ReactNode }) {
  const meta = useApi<Meta>("/api/meta");
  const runs = useApi<{ runs: RunSummary[] }>("/api/runs", (d) => (d?.runs.some((r) => isActive(r.status.state)) ? 5000 : 30000));
  const [selected, setSel] = useState<string[]>(loadSel);

  useEffect(() => {
    try {
      localStorage.setItem("openii-compare", JSON.stringify(selected));
    } catch {
      /* private mode */
    }
  }, [selected]);

  // drop selections for runs that no longer exist
  useEffect(() => {
    if (!runs.data) return;
    const ids = new Set(runs.data.runs.map((r) => r.id));
    setSel((s) => (s.every((x) => ids.has(x)) ? s : s.filter((x) => ids.has(x))));
  }, [runs.data]);

  const toggleSelected = useCallback((id: string) => {
    setSel((s) => (s.includes(id) ? s.filter((x) => x !== id) : s.length >= MAX_COMPARE ? s : [...s, id]));
  }, []);

  const value = useMemo<Store>(
    () => ({
      meta: meta.data,
      metaError: meta.error,
      runs: runs.data?.runs ?? null,
      runsError: runs.error,
      reloadRuns: runs.reload,
      reloadMeta: meta.reload,
      selected,
      toggleSelected,
      setSelected: (ids) => setSel(ids.slice(0, MAX_COMPARE)),
    }),
    [meta.data, meta.error, runs.data, runs.error, runs.reload, meta.reload, selected, toggleSelected],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useStore(): Store {
  const s = useContext(Ctx);
  if (!s) throw new Error("StoreProvider missing");
  return s;
}
