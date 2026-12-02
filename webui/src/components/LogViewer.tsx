import clsx from "clsx";
import { ArrowDownToLine, Pause } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type { LogChunk } from "../lib/types";

const MAX_CHARS = 400_000;

/** Tails a log through the API: first the last chunk, then whatever was
 * appended since (by byte offset) every `pollMs` while `live`. */
export function LogViewer({ url, live, height = 420, className }: { url: string | null; live: boolean; height?: number; className?: string }) {
  const [text, setText] = useState("");
  const [truncated, setTruncated] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [follow, setFollow] = useState(true);
  const offset = useRef<number | null>(null);
  const box = useRef<HTMLPreElement>(null);

  useEffect(() => {
    setText("");
    setError(null);
    offset.current = null;
    if (!url) return;
    let stop = false;
    let timer: number | undefined;
    const sep = url.includes("?") ? "&" : "?";
    const pull = async () => {
      try {
        const c = await api.get<LogChunk>(offset.current === null ? url : `${url}${sep}offset=${offset.current}`);
        if (stop) return;
        if (offset.current === null) setTruncated(c.truncated);
        if (offset.current !== null && c.offset < offset.current) {
          offset.current = null; // file was rotated or rewritten
        } else {
          offset.current = c.offset;
          if (c.text) setText((t) => { const n = t + c.text; return n.length > MAX_CHARS ? n.slice(n.length - MAX_CHARS) : n; });
        }
        setError(null);
      } catch (e) {
        if (!stop) setError((e as Error).message);
      }
      if (live && !stop) timer = window.setTimeout(pull, 2000);
    };
    pull();
    return () => {
      stop = true;
      window.clearTimeout(timer);
    };
  }, [url, live]);

  useEffect(() => {
    if (follow && box.current) box.current.scrollTop = box.current.scrollHeight;
  }, [text, follow]);

  return (
    <div className={clsx("relative overflow-hidden rounded-lg border border-line bg-[#0d1014]", className)}>
      <div className="flex items-center justify-between border-b border-white/10 px-3 py-1.5 text-[11px] text-white/50">
        <span>{truncated ? "Showing the end of the log" : "Log"}{live && <span className="ml-2 text-[#53c556]">● live</span>}</span>
        <button className="flex items-center gap-1 rounded px-1.5 py-0.5 hover:bg-white/10 hover:text-white/80" onClick={() => setFollow((f) => !f)}>
          {follow ? <><Pause size={11} /> Pause scroll</> : <><ArrowDownToLine size={11} /> Follow</>}
        </button>
      </div>
      <pre
        ref={box}
        onWheel={(e) => { if (e.deltaY < 0) setFollow(false); }}
        style={{ maxHeight: height, minHeight: 140 }}
        className="overflow-auto whitespace-pre-wrap break-all p-3 font-mono text-[11.5px] leading-relaxed text-[#d7dce3] scroll-thin"
      >
        {error ? <span className="text-[#eb6263]">{error}</span> : text || <span className="text-white/40">{url ? "(empty)" : "Select a log"}</span>}
      </pre>
    </div>
  );
}
