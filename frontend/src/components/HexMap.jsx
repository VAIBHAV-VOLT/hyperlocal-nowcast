import React from "react";

export default function HexMap({ city, horizon, layer }) {
  return (
    <div className="h-[540px] rounded-xl border border-slate-800 bg-slate-900/70 flex flex-col items-center justify-center p-6 text-center">
      <p className="text-lg font-semibold text-slate-200">
        Interactive H3 Map — {city.toUpperCase()} (+{horizon}h • {layer.toUpperCase()})
      </p>
      <p className="text-sm text-slate-400 mt-2 max-w-md">
        Connects to <code className="text-emerald-400">/api/v1/nowcast/{city}?horizon={horizon}&layer={layer}</code> once Stage 2A artifacts are generated.
      </p>
    </div>
  );
}
