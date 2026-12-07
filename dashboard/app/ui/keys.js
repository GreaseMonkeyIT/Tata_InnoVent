"use client";
// Keyboard control for the console pages (2026-12-06): every command that a demo needs is one key away,
// so a page can run from key presses alone (video/README.md: the recorder sends keys over the DevTools
// protocol, with no mouse and no window focus).
//
//   data-key="x"   a button or link with this attribute is clicked by key x (the first visible one).
//                  The click runs the same code as a mouse click.
//   data-spot      a window that the spotlight can show: "]" goes to the next window, "[" to the previous
//                  one. The spotlight scrolls the window into view and rings it for a moment.
//   ?demo=1        demo mode: a key also rings the control that it clicks, links stay in the same tab,
//                  and prototype choices hide. The mode stays on across the console's links.
// Keys never act while the operator types in a field, or with Ctrl, Alt or the Windows key held.
import { useEffect, useRef } from "react";

export const isDemo = () => typeof window !== "undefined" && new URLSearchParams(window.location.search).get("demo") === "1";

// the query string of a link to another console page: the theme, and demo mode when it is on
export function pageQuery(theme, extra = {}) {
  const p = new URLSearchParams({ theme, ...extra });
  if (isDemo()) p.set("demo", "1");
  return `?${p}`;
}
// the target of a link to another console page: the same tab in demo mode (one recorded tab)
export const pageTarget = (name) => (isDemo() ? undefined : name);

const visible = (el) => !!el && el.getClientRects().length > 0 && getComputedStyle(el).visibility !== "hidden";

export function ring(el, ms = 1400) {
  if (!el) return;
  el.classList.remove("kring");
  void el.offsetWidth;                       // restart the animation when the same control rings again
  el.classList.add("kring");
  setTimeout(() => el.classList.remove("kring"), ms);
}

// the spotlight: the next or previous [data-spot] window
let spot = -1;
export function spotlight(step) {
  const wins = [...document.querySelectorAll("[data-spot]")].filter(visible);
  if (!wins.length) return;
  spot = step === 0 ? 0 : (spot + step + wins.length) % wins.length;
  const el = wins[spot];
  el.scrollIntoView({ block: "nearest", behavior: "smooth" });
  ring(el, 6000);                            // about as long as one subtitle of the video
}

// useKeys(handler): handler(key, event) for the keys that the page handles itself; it returns true when
// it used the key. Every other key clicks the first visible [data-key] control.
export function useKeys(handler) {
  const cb = useRef(handler);
  cb.current = handler;
  useEffect(() => {
    const onKey = (e) => {
      if (e.ctrlKey || e.altKey || e.metaKey) return;
      const tag = e.target?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || e.target?.isContentEditable) return;
      if (e.key === "]" || e.key === "[") { spotlight(e.key === "]" ? 1 : -1); e.preventDefault(); return; }
      if (cb.current?.(e.key, e)) { e.preventDefault(); return; }
      const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
      const el = [...document.querySelectorAll(`[data-key="${CSS.escape(k)}"]`)].find(visible);
      if (!el) return;
      e.preventDefault();
      if (isDemo()) ring(el);
      el.click();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}
