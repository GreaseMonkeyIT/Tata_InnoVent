"use client";
// "Go to a machine" (2026-12-06): "/" opens a small window, the operator types part of a name, Enter
// picks the first match, Esc closes. The plant map selects the machine, the workspace inspects it.
import { useEffect, useRef, useState } from "react";

export default function GoTo({ names, onGo }) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const input = useRef(null);
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "/" || e.ctrlKey || e.altKey || e.metaKey) return;
      if (["INPUT", "TEXTAREA", "SELECT"].includes(e.target?.tagName)) return;
      e.preventDefault(); e.stopImmediatePropagation();
      setText(""); setOpen(true);
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);
  useEffect(() => { if (open) setTimeout(() => input.current?.focus(), 0); }, [open]);
  if (!open) return null;
  const t = text.trim().toLowerCase();
  const hits = (t ? names.filter((n) => n.toLowerCase().includes(t)) : names).slice(0, 8);
  const close = () => { setOpen(false); input.current?.blur(); };
  return (
    <div className="win goto" role="dialog" aria-label="Go to a machine">
      <div className="wh">Go to a machine<span className="meta">Enter picks the first match, Esc closes</span></div>
      <input ref={input} className="field" value={text} placeholder="Type part of a name, for example compressor"
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
          if (e.key === "Enter" && hits[0]) { e.preventDefault(); close(); onGo(hits[0]); }
        }} />
      <div className="hits">{hits.map((n, i) => <button key={n} className={i === 0 ? "on" : ""} onClick={() => { close(); onGo(n); }}>{n}</button>)}</div>
    </div>
  );
}
