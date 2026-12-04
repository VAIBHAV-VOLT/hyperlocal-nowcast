"""Fetches recent OpenAQ v3 hourly PM2.5 and Open-Meteo past+forecast weather."""
from datetime import datetime, timedelta, timezone
import os
import time
import pandas as pd
import requests

OPENAQ_BASE = "https://api.openaq.org/v3"
FORECAST_BASE = "https://api.open-meteo.com/v1/forecast"

WEATHER_VARS = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "surface_pressure",
    "wind_speed_10m",
    "wind_direction_10m",
    "shortwave_radiation",
]


def _fetch_sensor_recent_hours(sensor_id: int, station_name: str, api_key: str, lookback_hours: int = 48) -> pd.DataFrame:
    headers = {"X-API-Key": api_key}
    now_utc = datetime.now(timezone.utc)
    dt_from = (now_utc - timedelta(hours=lookback_hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
    dt_to = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")

    params = {
        "datetime_from": dt_from,
        "datetime_to": dt_to,
        "limit": 200,
        "page": 1,
    }
    for attempt in range(3):
        try:
            resp = requests.get(f"{OPENAQ_BASE}/sensors/{sensor_id}/hours", headers=headers, params=params, timeout=25)
            if resp.status_code == 429:
                time.sleep(3 * (attempt + 1))
                continue
            resp.raise_for_status()
            rows = []
            for item in resp.json().get("results", []):
                period = item.get("period") or {}
                dt_obj = period.get("datetimeFrom") or item.get("datetimeFrom") or {}
                ts = dt_obj.get("utc") if isinstance(dt_obj, dict) else dt_obj
                val = item.get("value")
                if ts is not None and val is not None:
                    fval = float(val)
                    if 0.0 <= fval <= 1500.0:
                        rows.append({
                            "station_name": str(station_name).strip(),
                            "sensor_id": int(sensor_id),
                            "timestamp": pd.to_datetime(ts, utc=True).floor("1h"),
                            "pm25": fval,
                        })
            df = pd.DataFrame(rows)
            if not df.empty:
                df = df.groupby(["station_name", "timestamp"], as_index=False)["pm25"].mean()
            return df
        except requests.RequestException:
            if attempt == 2:
                return pd.DataFrame()
            time.sleep(2 * (attempt + 1))
    return pd.DataFrame()


def _fetch_weather_past_forecast(lat: float, lon: float, station_name: str) -> pd.DataFrame:
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": ",".join(WEATHER_VARS),
        "past_days": 3,
        "forecast_days": 2,
        "timezone": "UTC",
    }
    try:
        resp = requests.get(FORECAST_BASE, params=params, timeout=30)
        resp.raise_for_status()
        hourly = resp.json().get("hourly", {})
        if not hourly or "time" not in hourly:
            return pd.DataFrame()
        df = pd.DataFrame(hourly)
        df["timestamp"] = pd.to_datetime(df["time"], utc=True).dt.floor("1h")
        df["station_name"] = str(station_name).strip()
        return df.drop(columns=["time"]).drop_duplicates(subset=["station_name", "timestamp"])
    except requests.RequestException:
        return pd.DataFrame()


def fetch_live_inputs(city_cfg: dict, sensors_df: pd.DataFrame | None = None, api_key: str | None = None) -> dict:
    key = api_key or os.getenv("OPENAQ_API_KEY", "")
    center_lat, center_lon = city_cfg.get("center", [26.9124, 75.7873])

    obs_parts = []
    wx_parts = []

    if sensors_df is not None and not sensors_df.empty and key:
        active = sensors_df.dropna(subset=["sensor_id", "station_name"]).drop_duplicates(subset=["sensor_id"])
        for _, row in active.iterrows():
            sid = int(row["sensor_id"])
            sname = str(row["station_name"]).strip()
            obs = _fetch_sensor_recent_hours(sid, sname, key, lookback_hours=48)
            if not obs.empty:
                obs_parts.append(obs)
            if pd.notna(row.get("lat")) and pd.notna(row.get("lon")):
                wx = _fetch_weather_past_forecast(float(row["lat"]), float(row["lon"]), sname)
                if not wx.empty:
                    wx_parts.append(wx)
            time.sleep(0.25)

    if not wx_parts:
        fallback_wx = _fetch_weather_past_forecast(float(center_lat), float(center_lon), city_cfg.get("name", "City"))
        if not fallback_wx.empty:
            wx_parts.append(fallback_wx)

    observations_df = pd.concat(obs_parts, ignore_index=True) if obs_parts else pd.DataFrame()
    forecast_df = pd.concat(wx_parts, ignore_index=True) if wx_parts else pd.DataFrame()

    return {
        "city_id": city_cfg.get("city_id"),
        "observations": observations_df,
        "forecast": forecast_df,
    }