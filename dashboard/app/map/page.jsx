"use client";
import "../ui/styles/tokens.css";
import "../ui/styles/ui.css";
import "./map.css";
import dynamic from "next/dynamic";

// Screen 1 of the two-screen prototype (2026-12-05): the plant map (private UI study v2, section 3.2).
const MapApp = dynamic(() => import("./MapApp"), { ssr: false });

export default function Page() {
  return <MapApp />;
}
