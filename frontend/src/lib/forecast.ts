export type ForecastLayer = "pm25" | "heat_index";
export type ForecastHorizon = 6 | 12 | 24;

export interface City {
  city_id: string;
  name: string;
  center: [number, number];
  zoom?: number;
}

export interface Station {
  station_name: string;
  lat: number;
  lon: number;
  current_pm25: number;
  pred_pm25: number;
  pred_heat_index_c: number;
  target_timestamp: string;
}

export interface ForecastProperties {
  h3_id: string;
  value: number;
  pm25?: number;
  heat_index_c?: number;
  heat_index?: number;
  [key: string]: unknown;
}

export interface ForecastFeature {
  type: "Feature";
  geometry: {
    type: "Polygon";
    coordinates: number[][][];
  };
  properties: ForecastProperties;
}

export interface ForecastFeatureCollection {
  type: "FeatureCollection";
  features: ForecastFeature[];
}

export interface BenchmarkMetrics {
  pm25_rmse?: number;
  pm25_mae?: number;
  spike_f1_100?: number;
  heat_index_rmse_c?: number;
  [key: string]: unknown;
}

export interface ContinualLearning {
  last_update_utc?: string;
  last_promoted_utc?: string;
  total_updates_promoted?: number;
  last_decision?: string;
}

export interface Nowcast {
  city: string;
  city_name: string;
  horizon_hours: number;
  layer: ForecastLayer;
  generated_at: string;
  target_timestamp: string;
  geojson: ForecastFeatureCollection;
  stations: Station[];
  benchmark_metrics: BenchmarkMetrics;
  continual_learning: ContinualLearning;
}

export interface CityMetrics {
  city: string;
  benchmark_metrics: BenchmarkMetrics | Record<string, BenchmarkMetrics>;
  continual_learning: ContinualLearning;
}

export interface RetrainResult {
  city: string;
  updated?: boolean;
  last_decision?: string;
  [key: string]: unknown;
}

export const DEMO_CITY: City = {
  city_id: "jaipur",
  name: "Jaipur",
  center: [26.9124, 75.7873],
  zoom: 12,
};

export const DEMO_CITIES: City[] = [DEMO_CITY];

const DEMO_HEX_VALUES = [
  [42, 31], [58, 33], [76, 36], [48, 32],
  [34, 30], [67, 35], [91, 39], [55, 34],
  [28, 29], [46, 32], [83, 37], [61, 35],
] as const;

const DEMO_STATIONS: Omit<Station, "target_timestamp">[] = [
  { station_name: "Mansarovar", lat: 26.8547, lon: 75.7641, current_pm25: 38, pred_pm25: 42, pred_heat_index_c: 33 },
  { station_name: "Vaishali Nagar", lat: 26.9129, lon: 75.7398, current_pm25: 52, pred_pm25: 58, pred_heat_index_c: 34 },
  { station_name: "Civil Lines", lat: 26.9098, lon: 75.7852, current_pm25: 63, pred_pm25: 76, pred_heat_index_c: 36 },
  { station_name: "MI Road", lat: 26.9181, lon: 75.8006, current_pm25: 44, pred_pm25: 48, pred_heat_index_c: 32 },
  { station_name: "Malviya Nagar", lat: 26.8543, lon: 75.8134, current_pm25: 74, pred_pm25: 91, pred_heat_index_c: 39 },
  { station_name: "Jhalana Doongri", lat: 26.8792, lon: 75.8314, current_pm25: 49, pred_pm25: 61, pred_heat_index_c: 35 },
];

function makeHexagon(lon: number, lat: number, radius: number): number[][][] {
  const vertices = Array.from({ length: 6 }, (_, index) => {
    const angle = (Math.PI / 3) * index;
    return [lon + Math.cos(angle) * radius, lat + Math.sin(angle) * radius * 0.82];
  });
  const first = vertices[0];
  return first ? [[...vertices, first]] : [[]];
}

export function makeDemoNowcast(
  horizon: ForecastHorizon,
  layer: ForecastLayer,
): Nowcast {
  const generatedAt = new Date();
  const targetTimestamp = new Date(generatedAt.getTime() + horizon * 60 * 60 * 1000).toISOString();
  const xOffsets = [-0.015, -0.005, 0.005, 0.015];
  const yOffsets = [-0.012, 0, 0.012];
  const features: ForecastFeature[] = DEMO_HEX_VALUES.map(([pm25, heat], index) => {
    const column = index % 4;
    const row = Math.floor(index / 4);
    const lon = DEMO_CITY.center[1] + (xOffsets[column] ?? 0);
    const lat = DEMO_CITY.center[0] + (yOffsets[row] ?? 0);
    const radius = 0.0058;
    return {
      type: "Feature",
      geometry: { type: "Polygon", coordinates: makeHexagon(lon, lat, radius) },
      properties: {
        h3_id: `881f${String(index + 1).padStart(10, "0")}`,
        value: layer === "pm25" ? pm25 : heat,
        pm25,
        heat_index_c: heat,
      },
    };
  });

  return {
    city: DEMO_CITY.city_id,
    city_name: DEMO_CITY.name,
    horizon_hours: horizon,
    layer,
    generated_at: generatedAt.toISOString(),
    target_timestamp: targetTimestamp,
    geojson: { type: "FeatureCollection", features },
    stations: DEMO_STATIONS.map((station) => ({ ...station, target_timestamp: targetTimestamp })),
    benchmark_metrics: {
      pm25_rmse: 8.4,
      pm25_mae: 6.1,
      spike_f1_100: 0.82,
      heat_index_rmse_c: 1.7,
    },
    continual_learning: {
      last_update_utc: "2026-12-04T08:30:00Z",
      last_promoted_utc: "2026-12-03T19:00:00Z",
      total_updates_promoted: 18,
      last_decision: "promoted",
    },
  };
}

export interface RiskBand {
  label: string;
  range: string;
  color: string;
}

export const PM25_BANDS: RiskBand[] = [
  { label: "Good", range: "< 35 µg/m³", color: "#10b981" },
  { label: "Moderate", range: "35 – 60 µg/m³", color: "#eab308" },
  { label: "Sensitive", range: "60 – 90 µg/m³", color: "#f97316" },
  { label: "Unhealthy", range: "90 – 150 µg/m³", color: "#ef4444" },
  { label: "Hazardous", range: "≥ 150 µg/m³", color: "#a855f7" },
];

export const HEAT_INDEX_BANDS: RiskBand[] = [
  { label: "Cool", range: "< 24 °C", color: "#06b6d4" },
  { label: "Comfortable", range: "24 – 29 °C", color: "#10b981" },
  { label: "Caution", range: "29 – 34 °C", color: "#eab308" },
  { label: "Extreme caution", range: "34 – 39 °C", color: "#f97316" },
  { label: "Danger", range: "≥ 39 °C", color: "#ef4444" },
];

export function getRiskBand(value: number, layer: ForecastLayer): RiskBand {
  if (layer === "pm25") {
    if (value < 35) return PM25_BANDS[0]!;
    if (value < 60) return PM25_BANDS[1]!;
    if (value < 90) return PM25_BANDS[2]!;
    if (value < 150) return PM25_BANDS[3]!;
    return PM25_BANDS[4]!;
  }

  if (value < 24) return HEAT_INDEX_BANDS[0]!;
  if (value < 29) return HEAT_INDEX_BANDS[1]!;
  if (value < 34) return HEAT_INDEX_BANDS[2]!;
  if (value < 39) return HEAT_INDEX_BANDS[3]!;
  return HEAT_INDEX_BANDS[4]!;
}

export function formatIndianTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: true,
  }).format(date);
}

export function formatMetric(value: unknown, digits = 1): string {
  if (typeof value !== "number" || !Number.isFinite(value)) return "—";
  return value.toFixed(digits);
}