import React from "react";

export default function HorizonControl({ city, setCity, horizon, setHorizon, layer, setLayer }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4 space-y-4">
      <h2 className="font-semibold text-sm uppercase tracking-wider text-slate-400">
        Nowcast Controls
      </h2>

      <div>
        <label className="block text-xs text-slate-400 mb-1">City</label>
        <select
          value={city}
          onChange={(e) => setCity(e.target.value)}
          className="w-full rounded-lg bg-slate-800 border border-slate-700 px-3 py-2 text-sm"
        >
          <option value="jaipur">Jaipur (Active)</option>
        </select>
      </div>

      <div>
        <label className="block text-xs text-slate-400 mb-1">Forecast Horizon</label>
        <div className="grid grid-cols-3 gap-2">
          {[6, 12, 24].map((h) => (
            <button
              key={h}
              onClick={() => setHorizon(h)}
              className={`py-2 rounded-lg text-sm font-medium border ${
                horizon === h
                  ? "bg-emerald-500/20 border-emerald-400 text-emerald-300"
                  : "bg-slate-800 border-slate-700 text-slate-300"
              }`}
            >
              +{h}h
            </button>
          ))}
        </div>
      </div>

      <div>
        <label className="block text-xs text-slate-400 mb-1">Map Layer</label>
        <div className="grid grid-cols-2 gap-2">
          {[
            { id: "pm25", label: "PM2.5" },
            { id: "heat_index", label: "Heat Index" },
          ].map((item) => (
            <button
              key={item.id}
              onClick={() => setLayer(item.id)}
              className={`py-2 rounded-lg text-sm font-medium border ${
                layer === item.id
                  ? "bg-sky-500/20 border-sky-400 text-sky-300"
                  : "bg-slate-800 border-slate-700 text-slate-300"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
