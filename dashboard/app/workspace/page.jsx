"use client";
import "../ui/styles/tokens.css";
import "../ui/styles/ui.css";
import dynamic from "next/dynamic";

// Screen 2 of the two-screen prototype (2026-12-05): the plant workspace. For now it is the console of
// `/` (the 3D floor, the windows, the drawers) linked to the plant map by sync.js. The lenses and the
// owner's mode of the UI study v2 (section 3.3) come later.
const UiApp = dynamic(() => import("../ui/UiApp"), { ssr: false });

export default function Page() {
  return <UiApp />;
}
