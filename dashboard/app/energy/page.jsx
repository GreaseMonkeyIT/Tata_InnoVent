"use client";
import "../ui/styles/tokens.css";
import "../ui/styles/ui.css";
import "./energy.css";
import dynamic from "next/dynamic";

// Energy and maintenance (2026-12-05): the dedicated section of the energy ledger and the owner's view.
const EnergyApp = dynamic(() => import("./EnergyApp"), { ssr: false });

export default function Page() {
  return <EnergyApp />;
}
