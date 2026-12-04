import type { City, CityMetrics, ForecastHorizon, ForecastLayer, Nowcast, RetrainResult } from "@/lib/forecast";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "http://127.0.0.1:8000").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
    this.name = "ApiError";
  }
}

export class ApiUnavailableError extends Error {
  constructor(message = "The forecast service could not be reached.") {
    super(message);
    this.name = "ApiUnavailableError";
  }
}

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 35000);

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      signal: controller.signal,
      headers: { Accept: "application/json", ...init?.headers },
    });
    if (!response.ok) {
      throw new ApiError(`Request failed (${response.status}).`, response.status);
    }
    return (await response.json()) as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (error instanceof Error && (error.name === "TypeError" || error.name === "AbortError")) {
      throw new ApiUnavailableError();
    }
    throw error;
  } finally {
    clearTimeout(timeout);
  }
}

export async function getCities(): Promise<City[]> {
  const result = await requestJson<{ cities: City[] }>("/api/v1/cities");
  return result.cities;
}

export function getNowcast(
  city: string,
  horizon: ForecastHorizon,
  layer: ForecastLayer,
): Promise<Nowcast> {
  const query = new URLSearchParams({ horizon: String(horizon), layer });
  return requestJson<Nowcast>(`/api/v1/nowcast/${encodeURIComponent(city)}?${query.toString()}`);
}

export function getMetrics(city: string): Promise<CityMetrics> {
  return requestJson<CityMetrics>(`/api/v1/metrics/${encodeURIComponent(city)}`);
}

export function runRetrain(city: string): Promise<RetrainResult> {
  return requestJson<RetrainResult>(`/api/v1/retrain/${encodeURIComponent(city)}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
  });
}