import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { credentials: "same-origin", ...init });
  const text = await r.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    /* not JSON */
  }
  if (!r.ok) {
    const msg = (body as { error?: string } | null)?.error ?? `${r.status} ${r.statusText}`;
    throw new ApiError(r.status, msg);
  }
  return body as T;
}

export const api = {
  get: <T,>(path: string) => request<T>(path),
  post: <T,>(path: string, body: unknown) =>
    request<T>(path, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-OpenII-Request": "1" },
      body: JSON.stringify(body),
    }),
};

export const q = (params: Record<string, string | number | undefined | null>) =>
  Object.entries(params)
    .filter(([, v]) => v !== undefined && v !== null && v !== "")
    .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
    .join("&");

/** Fetch a resource, optionally re-polling every `pollMs` while the tab is
 * visible. Keeps the previous data during refetch (no flash). */
export function useApi<T>(path: string | null, pollMs?: number | ((d: T | null) => number | undefined)) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | Error | null>(null);
  const [loading, setLoading] = useState(false);
  const dataRef = useRef<T | null>(null);
  const tick = useRef(0);

  const load = useCallback(async () => {
    if (!path) return;
    const mine = ++tick.current;
    setLoading(true);
    try {
      const d = await api.get<T>(path);
      if (mine !== tick.current) return;
      dataRef.current = d;
      setData(d);
      setError(null);
    } catch (e) {
      if (mine === tick.current) setError(e as Error);
    } finally {
      if (mine === tick.current) setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    setData(null);
    dataRef.current = null;
    load();
  }, [load]);

  useEffect(() => {
    if (!path || !pollMs) return;
    let t: number | undefined;
    const schedule = () => {
      const ms = typeof pollMs === "function" ? pollMs(dataRef.current) : pollMs;
      if (!ms) return;
      t = window.setTimeout(async () => {
        if (document.visibilityState === "visible") await load();
        schedule();
      }, ms);
    };
    schedule();
    return () => window.clearTimeout(t);
  }, [path, pollMs, load]);

  return { data, error, loading, reload: load };
}
