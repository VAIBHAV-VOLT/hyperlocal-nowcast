import React from "react";

export default function AccuracyBadge({ city, horizon }) {
  return (
    <div className="rounded-lg border border-slate-800 bg-slate-900 px-3 py-2 text-xs text-slate-300">
      <span>Engine: </span>
      <span className="font-semibold text-emerald-400">3-Yr Hybrid (Gated)</span>
      <span className="mx-2 text-slate-600">|</span>
      <span>{city.toUpperCase()} +{horizon}h</span>
    </div>
  );
}
