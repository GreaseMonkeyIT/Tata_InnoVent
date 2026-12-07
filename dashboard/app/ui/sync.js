"use client";
// The link between the two screens (2026-12-05, private UI study v2 section 4): the plant map (screen 1)
// and the plant workspace (screen 2) are two tabs of one origin. They share the selection and the
// acknowledgments over a BroadcastChannel (all major browsers since March 2022). A message never
// returns to the tab that sent it, so a tab that re-sends what it received makes no loop.
//
//   { type: "select", name }      a machine was picked (null: the selection was cleared)
//   { type: "ack", station }      the alarms of a station were acknowledged
//   { type: "hello", role }       a tab opened (the map answers with its selection)
import { useEffect, useRef } from "react";

const NAME = "visr-screens";

export function useScreens(onMessage) {
  const ch = useRef(null);
  const cb = useRef(onMessage);
  cb.current = onMessage;
  useEffect(() => {
    if (typeof BroadcastChannel === "undefined") return undefined;
    const c = new BroadcastChannel(NAME);
    c.onmessage = (e) => cb.current?.(e.data || {});
    ch.current = c;
    return () => { c.close(); ch.current = null; };
  }, []);
  return (msg) => ch.current?.postMessage(msg);
}

// Open the workspace on another screen. With the Window Management API (Chromium, with the user's
// permission) the window goes to the first screen that is not this one; else the browser places it.
export async function openWorkspace(search = "") {
  const url = `/workspace${search}`;
  try {
    if (window.screen?.isExtended && window.getScreenDetails) {
      const d = await window.getScreenDetails();
      const other = d.screens.find((s) => s !== d.currentScreen);
      if (other) {
        const f = `left=${other.availLeft},top=${other.availTop},width=${other.availWidth},height=${other.availHeight}`;
        if (window.open(url, "visr-workspace", f)) return;
      }
    }
  } catch { /* permission refused or not available: the plain open below */ }
  window.open(url, "visr-workspace");
}
