import React from "react";

export default function StationDrawer({ city, horizon }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <h2 className="font-semibold text-sm uppercase tracking-wider text-slate-400 mb-2">
        Stations ({city}) • +{horizon}h
      </h2>
      <p className="text-xs text-slate-400">
        Live CPCB station actuals vs. +{horizon}h model forecasts will populate here from the FastAPI backend.
      </p>
    </div>
  );
}
