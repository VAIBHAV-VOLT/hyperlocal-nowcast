import { createFileRoute, ClientOnly } from "@tanstack/react-router";
import { Suspense, lazy, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  ArrowDownRight,
  ArrowUpRight,
  Check,
  ChevronDown,
  Clock3,
  CloudOff,
  Flame,
  Gauge,
  LoaderCircle,
  MapPin,
  RefreshCw,
  ShieldCheck,
  Signal,
  Sparkles,
  ThermometerSun,
  Wind,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { getCities, getMetrics, getNowcast, runRetrain, ApiError, ApiUnavailableError } from "@/api/nowcastApi";
import {
  DEMO_CITIES,
  DEMO_CITY,
  formatIndianTime,
  formatMetric,
  makeDemoNowcast,
  type BenchmarkMetrics,
  type City,
  type ForecastHorizon,
  type ForecastLayer,
  type Nowcast,
  type RetrainResult,
  type Station,
} from "@/lib/forecast";

const NowcastMap = lazy(() => import("@/components/NowcastMap"));

export const Route = createFileRoute("/")({
  head: () => ({
    meta: [
      { title: "Hyper-Local Air & Heat Nowcast | Jaipur" },
      {
        name: "description",
        content: "A live neighborhood-level PM2.5 and heat index forecast for Jaipur, with monitoring station readings and model health.",
      },
      { property: "og:title", content: "Hyper-Local Air & Heat Nowcast | Jaipur" },
      {
        property: "og:description",
        content: "Explore neighborhood air quality, heat risk, station readings and forecast model health for Jaipur.",
      },
      { property: "og:type", content: "website" },
      { name: "twitter:card", content: "summary_large_image" },
    ],
  }),
  component: Index,
});

const HORIZONS: ForecastHorizon[] = [6, 12, 24];

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return `The live forecast service returned an error (${error.status}).`;
  if (error instanceof Error) return error.message;
  return "Something interrupted the forecast request. Please try again.";
}

function getAverage(stations: Station[], field: "pred_pm25" | "pred_heat_index_c"): number {
  if (stations.length === 0) return 0;
  return stations.reduce((sum, station) => sum + station[field], 0) / stations.length;
}

function formatValue(value: number, digits = 0): string {
  return new Intl.NumberFormat("en-IN", { maximumFractionDigits: digits }).format(value);
}

function resolveHorizonMetrics(
  raw: BenchmarkMetrics | Record<string, BenchmarkMetrics> | null | undefined,
  horizon: ForecastHorizon,
): BenchmarkMetrics | null {
  if (!raw || typeof raw !== "object") return null;
  const horizonKey = `+${horizon}h`;
  const nested = (raw as Record<string, unknown>)[horizonKey];
  if (nested && typeof nested === "object") {
    return nested as BenchmarkMetrics;
  }
  if ("pm25_rmse" in raw || "pm25_mae" in raw || "spike_f1_100" in raw) {
    return raw as BenchmarkMetrics;
  }
  return null;
}

function Index() {
  const [cities, setCities] = useState<City[]>(DEMO_CITIES);
  const [cityId, setCityId] = useState(DEMO_CITY.city_id);
  const [horizon, setHorizon] = useState<ForecastHorizon>(6);
  const [layer, setLayer] = useState<ForecastLayer>("pm25");
  const [nowcast, setNowcast] = useState<Nowcast | null>(null);
  const [metrics, setMetrics] = useState<BenchmarkMetrics | null>(null);
  const [offlineMode, setOfflineMode] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedStation, setSelectedStation] = useState<string | null>(null);
  const [retraining, setRetraining] = useState(false);
  const [retrainResult, setRetrainResult] = useState<RetrainResult | null>(null);
  const requestId = useRef(0);

  const city = cities.find((item) => item.city_id === cityId) ?? DEMO_CITY;
  const stations = nowcast?.stations ?? [];
  const benchmarkMetrics =
    resolveHorizonMetrics(nowcast?.benchmark_metrics, horizon) ??
    resolveHorizonMetrics(metrics, horizon);
  const continualLearning = nowcast?.continual_learning;
  const averagePm25 = getAverage(stations, "pred_pm25");
  const peakPm25 = stations.length ? Math.max(...stations.map((station) => station.pred_pm25)) : 0;
  const averageHeat = getAverage(stations, "pred_heat_index_c");
  const lastDecision = retrainResult?.last_decision ?? continualLearning?.last_decision ?? "awaiting update";
  const totalPromoted =
    typeof retrainResult?.["total_updates_promoted"] === "number"
      ? (retrainResult["total_updates_promoted"] as number)
      : (continualLearning?.total_updates_promoted ?? 0);
  const lastUpdateUtc =
    typeof retrainResult?.["last_update_utc"] === "string"
      ? (retrainResult["last_update_utc"] as string)
      : continualLearning?.last_update_utc;
  const decisionPromoted = lastDecision.toLowerCase().includes("promot");

  async function loadForecast(
    nextCity: string,
    nextHorizon: ForecastHorizon,
    nextLayer: ForecastLayer,
    preserveRetrain = false,
  ) {
    const activeRequest = ++requestId.current;
    setLoading(true);
    setError(null);
    if (!preserveRetrain) {
      setRetrainResult(null);
    }

    const [forecastResult, metricsResult] = await Promise.allSettled([
      getNowcast(nextCity, nextHorizon, nextLayer),
      getMetrics(nextCity),
    ]);

    if (activeRequest !== requestId.current) return;

    if (forecastResult.status === "rejected") {
      const forecastError = forecastResult.reason;
      if (forecastError instanceof ApiUnavailableError) {
        setCities(DEMO_CITIES);
        setCityId(DEMO_CITY.city_id);
        setNowcast(makeDemoNowcast(nextHorizon, nextLayer));
        setMetrics(null);
        setOfflineMode(true);
        setSelectedStation(null);
      } else {
        setError(errorMessage(forecastError));
      }
      setLoading(false);
      return;
    }

    const forecast = forecastResult.value;
    setNowcast(forecast);
    setOfflineMode(false);
    setSelectedStation(null);
    if (metricsResult.status === "fulfilled") {
      setMetrics(
        resolveHorizonMetrics(metricsResult.value.benchmark_metrics, nextHorizon) ??
          forecast.benchmark_metrics,
      );
    } else {
      setMetrics(forecast.benchmark_metrics);
      setError(`Forecast loaded, but validation metrics could not be refreshed. ${errorMessage(metricsResult.reason)}`);
    }
    setLoading(false);
  }

  useEffect(() => {
    let active = true;
    async function boot() {
      try {
        const availableCities = await getCities();
        if (!active) return;
        if (availableCities.length === 0) {
          setError("The live service returned no cities to forecast.");
          setLoading(false);
          return;
        }
        setCities(availableCities);
        const defaultCity = availableCities.find((item) => item.city_id === "jaipur") ?? availableCities[0];
        if (!defaultCity) {
          setLoading(false);
          return;
        }
        setCityId(defaultCity.city_id);
        await loadForecast(defaultCity.city_id, horizon, layer);
      } catch (bootError) {
        if (!active) return;
        if (bootError instanceof ApiUnavailableError) {
          setCities(DEMO_CITIES);
          setCityId(DEMO_CITY.city_id);
          setNowcast(makeDemoNowcast(horizon, layer));
          setOfflineMode(true);
          setLoading(false);
          return;
        }
        setError(errorMessage(bootError));
        setLoading(false);
      }
    }
    void boot();
    return () => {
      active = false;
      requestId.current += 1;
    };
  }, []);

  async function handleRetrain() {
    setRetraining(true);
    setError(null);
    try {
      const result = await runRetrain(cityId);
      setRetrainResult(result);
      await loadForecast(cityId, horizon, layer, true);
    } catch (retrainError) {
      setError(errorMessage(retrainError));
    } finally {
      setRetraining(false);
    }
  }

  const activeStation = stations.find((station) => station.station_name === selectedStation);

  return (
    <main className="nowcast-shell">
      <header className="control-bar">
        <div className="brand-lockup">
          <div className="brand-mark" aria-hidden="true"><Wind size={19} strokeWidth={1.8} /></div>
          <div className="brand-copy">
            <p className="brand-title">Hyper-Local <span>Air & Heat</span></p>
            <p className="brand-subtitle">NOWCAST INTELLIGENCE <span>·</span> INDIA</p>
          </div>
        </div>

        <div className={`service-status ${offlineMode ? "is-offline" : "is-live"}`}>
          {offlineMode ? <CloudOff size={13} /> : <span className="live-dot" />}
          <span>{offlineMode ? "Offline Demo Mode" : "Live API"}</span>
        </div>

        <div className="control-divider" />

        <label className="city-control">
          <span className="control-label">CITY</span>
          <span className="city-select-wrap">
            <MapPin size={14} aria-hidden="true" />
            <select
              value={cityId}
              onChange={(event) => {
                const nextCity = event.target.value;
                setCityId(nextCity);
                void loadForecast(nextCity, horizon, layer);
              }}
              aria-label="Select city"
            >
              {cities.map((item) => <option value={item.city_id} key={item.city_id}>{item.name}</option>)}
            </select>
            <ChevronDown size={13} aria-hidden="true" />
          </span>
        </label>

        <div className="control-group">
          <span className="control-label">FORECAST</span>
          <div className="segmented-control" role="group" aria-label="Forecast horizon">
            {HORIZONS.map((item) => (
              <Button
                key={item}
                type="button"
                variant="ghost"
                className={`segment-button ${horizon === item ? "is-selected" : ""}`}
                aria-pressed={horizon === item}
                onClick={() => {
                  setHorizon(item);
                  void loadForecast(cityId, item, layer);
                }}
              >
                +{item}h
              </Button>
            ))}
          </div>
        </div>

        <div className="control-group layer-control">
          <span className="control-label">LAYER</span>
          <div className="segmented-control" role="group" aria-label="Map layer">
            <Button
              type="button"
              variant="ghost"
              className={`segment-button layer-button ${layer === "pm25" ? "is-selected" : ""}`}
              aria-pressed={layer === "pm25"}
              onClick={() => {
                setLayer("pm25");
                void loadForecast(cityId, horizon, "pm25");
              }}
            >
              <Wind size={13} /> PM2.5
            </Button>
            <Button
              type="button"
              variant="ghost"
              className={`segment-button layer-button ${layer === "heat_index" ? "is-selected" : ""}`}
              aria-pressed={layer === "heat_index"}
              onClick={() => {
                setLayer("heat_index");
                void loadForecast(cityId, horizon, "heat_index");
              }}
            >
              <ThermometerSun size={13} /> Heat
            </Button>
          </div>
        </div>

        <Button
          type="button"
          variant="outline"
          size="icon"
          className="refresh-button"
          aria-label="Refresh forecast"
          title="Refresh forecast"
          disabled={loading}
          onClick={() => void loadForecast(cityId, horizon, layer)}
        >
          <RefreshCw size={15} className={loading ? "spin-icon" : ""} />
        </Button>
      </header>

      {error && (
        <div className="error-banner" role="alert">
          <AlertCircle size={16} />
          <span>{error}</span>
          <Button type="button" variant="outline" size="sm" onClick={() => void loadForecast(cityId, horizon, layer)}>
            Retry
          </Button>
          <Button type="button" variant="ghost" size="icon" className="dismiss-error" aria-label="Dismiss error" onClick={() => setError(null)}>
            <span aria-hidden="true">×</span>
          </Button>
        </div>
      )}

      <div className="dashboard-grid">
        <section className="map-panel" aria-label={`${city.name} neighborhood forecast map`}>
          <div className="map-stage">
            {loading && !nowcast ? (
              <div className="map-skeleton" aria-label="Loading forecast map">
                <div className="skeleton-grid-lines" />
                <div className="loading-orbit"><LoaderCircle size={22} /><span>Loading neighborhood forecast</span></div>
              </div>
            ) : nowcast ? (
              <ClientOnly fallback={<div className="map-skeleton" aria-label="Loading map" />}>
                <Suspense fallback={<div className="map-skeleton" aria-label="Loading map tiles" />}>
                  <NowcastMap
                    city={city}
                    horizon={horizon}
                    layer={layer}
                    generatedAt={nowcast.generated_at}
                    geojson={nowcast.geojson}
                    stations={stations}
                    selectedStation={selectedStation}
                    onSelectStation={setSelectedStation}
                  />
                </Suspense>
              </ClientOnly>
            ) : (
              <div className="map-error-state">
                <Signal size={22} />
                <strong>Forecast unavailable</strong>
                <span>Retry the live service to load a neighborhood map.</span>
                <Button type="button" variant="outline" onClick={() => void loadForecast(cityId, horizon, layer)}>Retry</Button>
              </div>
            )}
            {loading && nowcast && <div className="map-refresh-indicator"><LoaderCircle size={13} /> Updating forecast</div>}
          </div>
          <div className="map-footer">
            <span><span className="footer-status-dot" /> {offlineMode ? "DEMO DATASET" : "NEIGHBORHOOD GRID"}</span>
            <span>GENERATED {nowcast ? formatIndianTime(nowcast.generated_at) : "—"} IST</span>
          </div>
        </section>

        <aside className="intelligence-sidebar">
          <div className="sidebar-heading">
            <div>
              <p className="section-eyebrow">CITY INTELLIGENCE</p>
              <h1>{nowcast?.city_name ?? city.name}</h1>
            </div>
            <div className="target-clock">
              <Clock3 size={14} />
              <span>+{horizon}H</span>
            </div>
          </div>

          {loading && !nowcast ? (
            <div className="sidebar-skeleton" aria-label="Loading city summary">
              <div className="skeleton-kpi-grid"><span /><span /><span /><span /></div>
              <span className="skeleton-line" /><span className="skeleton-line short" />
            </div>
          ) : (
            <>
              <section className="summary-section" aria-labelledby="summary-heading">
                <div className="section-title-row">
                  <h2 id="summary-heading">City summary</h2>
                  <span className="section-note">PREDICTED</span>
                </div>
                <div className="kpi-grid">
                  <article className="kpi-tile kpi-air">
                    <div className="kpi-icon"><Wind size={15} /></div>
                    <p className="kpi-label">AVG PM2.5</p>
                    <p className="kpi-value">{formatValue(averagePm25)}<span>µg/m³</span></p>
                  </article>
                  <article className="kpi-tile kpi-hotspot">
                    <div className="kpi-icon"><Activity size={15} /></div>
                    <p className="kpi-label">PEAK HOTSPOT</p>
                    <p className="kpi-value">{formatValue(peakPm25)}<span>µg/m³</span></p>
                  </article>
                  <article className="kpi-tile kpi-heat">
                    <div className="kpi-icon"><Flame size={15} /></div>
                    <p className="kpi-label">AVG HEAT INDEX</p>
                    <p className="kpi-value">{formatValue(averageHeat, 1)}<span>°C</span></p>
                  </article>
                  <article className="kpi-tile kpi-target">
                    <div className="kpi-icon"><Clock3 size={15} /></div>
                    <p className="kpi-label">TARGET TIME · IST</p>
                    <p className="kpi-target-value">{nowcast ? formatIndianTime(nowcast.target_timestamp) : "—"}</p>
                  </article>
                </div>
              </section>

              <section className="station-section" aria-labelledby="stations-heading">
                <div className="section-title-row station-title-row">
                  <h2 id="stations-heading">Station nowcast</h2>
                  <span className="station-count">{stations.length.toString().padStart(2, "0")} SITES</span>
                </div>
                <div className="station-column-labels" aria-hidden="true">
                  <span>MONITOR</span><span>CURRENT</span><span>FORECAST</span>
                </div>
                <div className="station-list" role="list" aria-label="Monitoring stations">
                  {stations.map((station) => {
                    const delta = station.pred_pm25 - station.current_pm25;
                    const selected = station.station_name === selectedStation;
                    return (
                      <Button
                        key={station.station_name}
                        type="button"
                        variant="ghost"
                        className={`station-row ${selected ? "is-active" : ""}`}
                        aria-pressed={selected}
                        onClick={() => setSelectedStation(selected ? null : station.station_name)}
                      >
                        <span className="station-name"><span className="station-row-dot" />{station.station_name}</span>
                        <span className="station-current">{formatValue(station.current_pm25)}</span>
                        <span className={`station-forecast ${delta > 0 ? "delta-up" : delta < 0 ? "delta-down" : ""}`}>
                          {delta > 0 ? <ArrowUpRight size={13} /> : delta < 0 ? <ArrowDownRight size={13} /> : null}
                          {formatValue(station.pred_pm25)}
                          <small>{delta > 0 ? `+${formatValue(delta)}` : delta < 0 ? formatValue(delta) : "±0"}</small>
                        </span>
                        <span className="station-heat"><ThermometerSun size={12} />{formatValue(station.pred_heat_index_c, 1)}°</span>
                      </Button>
                    );
                  })}
                  {stations.length === 0 && <p className="empty-stations">No monitoring stations in this forecast.</p>}
                </div>
                {activeStation && (
                  <div className="selected-station-note">
                    <MapPin size={12} /> {activeStation.station_name} selected on map
                  </div>
                )}
              </section>

              <section className="model-section" aria-labelledby="model-heading">
                <div className="rounded-md border border-slate-800 bg-slate-900/80 p-3.5">
                  <div className="section-title-row model-title-row">
                    <h2 id="model-heading">Model &amp; Continual Learning</h2>
                    <span className="validation-horizon">VALIDATION · +{horizon}H</span>
                  </div>
                  <div className="validation-grid">
                    <div><span>PM2.5 RMSE</span><strong>{formatMetric(benchmarkMetrics?.pm25_rmse)} <small>µg/m³</small></strong></div>
                    <div><span>PM2.5 MAE</span><strong>{formatMetric(benchmarkMetrics?.pm25_mae)} <small>µg/m³</small></strong></div>
                    <div><span>Spike F1 ≥100</span><strong>{formatMetric(benchmarkMetrics?.spike_f1_100, 2)}</strong></div>
                    <div><span>Heat RMSE</span><strong>{formatMetric(benchmarkMetrics?.heat_index_rmse_c)} <small>°C</small></strong></div>
                  </div>
                  <div className="learning-status">
                    <div className={`decision-icon ${decisionPromoted ? "promoted" : "pending"}`}>
                      {decisionPromoted ? <Check size={14} /> : <ShieldCheck size={14} />}
                    </div>
                    <div className="learning-copy">
                      <span>SHADOW-GATED UPDATE</span>
                      <strong title={lastDecision}>{lastDecision.replaceAll("_", " ")}</strong>
                    </div>
                    <span className="promotion-count">{totalPromoted}<small> PROMOTED</small></span>
                  </div>
                  <Button
                    type="button"
                    variant="outline"
                    className="retrain-button"
                    disabled={offlineMode || retraining || loading}
                    onClick={() => void handleRetrain()}
                    title={offlineMode ? "Unavailable while using the offline demo" : "Run a shadow-gated model update"}
                  >
                    {retraining ? <LoaderCircle size={15} className="spin-icon" /> : <Sparkles size={15} />}
                    {retraining ? "Running shadow update…" : offlineMode ? "Unavailable offline" : "Run Shadow Update"}
                  </Button>
                  <p className="last-update-note">
                    <Gauge size={12} /> Last evaluation:{" "}
                    {lastUpdateUtc ? `${formatIndianTime(lastUpdateUtc)} IST` : "Not yet evaluated"}
                  </p>
                </div>
              </section>
            </>
          )}
        </aside>
      </div>
    </main>
  );
}
