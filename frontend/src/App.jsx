import React, { useState } from "react";
import HexMap from "./components/HexMap";
import HorizonControl from "./components/HorizonControl";
import StationDrawer from "./components/StationDrawer";
import AccuracyBadge from "./components/AccuracyBadge";

export default function App() {
  const [city, setCity] = useState("jaipur");
  const [horizon, setHorizon] = useState(6);
  const [layer, setLayer] = useState("pm25");

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100 p-6">
      <header className="flex flex-wrap items-center justify-between gap-4 border-b border-slate-800 pb-4 mb-6">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">
            Hyper-Local Air Quality & Heat Island Nowcaster
          </h1>
          <p className="text-sm text-slate-400">
            Stage 2 Multi-Year • Festive-Aware • Continual Learning Engine
          </p>
        </div>
        <AccuracyBadge city={city} horizon={horizon} />
      </header>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <aside className="lg:col-span-3 space-y-6">
          <HorizonControl
            city={city}
            setCity={setCity}
            horizon={horizon}
            setHorizon={setHorizon}
            layer={layer}
            setLayer={setLayer}
          />
          <StationDrawer city={city} horizon={horizon} />
        </aside>

        <main className="lg:col-span-9">
          <HexMap city={city} horizon={horizon} layer={layer} />
        </main>
      </div>
    </div>
  );
}
