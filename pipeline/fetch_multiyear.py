"""Fetch multi-year historical CPCB PM2.5 (OpenAQ v3) and ERA5 weather (Open-Meteo)."""
import argparse
import json
import os
import time
from pathlib import Path
import numpy as np
import pandas as pd
import requests

from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
load_dotenv()

OPENAQ_BASE = "https://api.openaq.org/v3"
ARCHIVE_BASE = "https://archive-api.open-meteo.com/v1/archive"

WEATHER_VARS = [
    "temperature_2m",
    "relative_humidity_2m",
    "dew_point_2m",
    "surface_pressure",
    "wind_speed_10m",
    "wind_direction_10m",
    "shortwave_radiation",
]


def discover_pm25_sensors(bbox, api_key: str, station_names=None) -> pd.DataFrame:
    min_lon, min_lat, max_lon, max_lat = bbox
    headers = {"X-API-Key": api_key}
    params = {
        "bbox": f"{min_lon},{min_lat},{max_lon},{max_lat}",
        "parameters_id": 2,  # PM2.5
        "limit": 100,
        "page": 1,
    }
    resp = requests.get(f"{OPENAQ_BASE}/locations", headers=headers, params=params, timeout=30)
    resp.raise_for_status()

    rows = []
    allowed = set(station_names) if station_names else None
    for loc in resp.json().get("results", []):
        name = loc.get("name", "")
        if allowed and name not in allowed:
            continue
        coords = loc.get("coordinates") or {}
        lat, lon = coords.get("latitude"), coords.get("longitude")
        for sensor in loc.get("sensors", []):
            param = sensor.get("parameter") or {}
            if param.get("name") == "pm25" or param.get("id") == 2:
                rows.append({
                    "station_name": name,
                    "location_id": loc.get("id"),
                    "sensor_id": sensor.get("id"),
                    "lat": lat,
                    "lon": lon,
                })
    return pd.DataFrame(rows).drop_duplicates(subset=["sensor_id"])



def month_chunks(start_date: str, end_date: str, step_days: int = 180):
    cur = datetime.fromisoformat(start_date).replace(tzinfo=timezone.utc)
    end = datetime.fromisoformat(end_date).replace(tzinfo=timezone.utc)
    while cur <= end:
        nxt = min(cur + timedelta(days=step_days), end)
        yield (
            cur.strftime("%Y-%m-%dT00:00:00Z"),
            nxt.strftime("%Y-%m-%dT23:59:59Z"),
        )
        cur = nxt + timedelta(days=1)


def _extract_ts_and_val(item: dict):
    period = item.get("period") or {}
    dt_from = (
        period.get("datetimeFrom")
        or period.get("datetime_from")
        or item.get("datetimeFrom")
        or item.get("datetime_from")
        or item.get("date")
        or item.get("timestamp")
    )
    if isinstance(dt_from, dict):
        ts = dt_from.get("utc") or dt_from.get("local")
    else:
        ts = dt_from

    val = item.get("value")
    if val is None and isinstance(item.get("summary"), dict):
        val = item["summary"].get("avg")

    if ts is None or val is None:
        return None, None
    try:
        fval = float(val)
    except (TypeError, ValueError):
        return None, None
    if not (0.0 <= fval <= 1500.0):
        return None, None
    return ts, fval


def fetch_sensor_hours(sensor_id: int, station_name: str, start_date: str, end_date: str, api_key: str) -> pd.DataFrame:
    headers = {"X-API-Key": api_key}
    rows = []

    for chunk_from, chunk_to in month_chunks(start_date, end_date, step_days=180):
        page = 1
        while True:
            params = {
                "datetime_from": chunk_from,
                "datetime_to": chunk_to,
                "limit": 1000,
                "page": page,
            }
            resp = None
            for attempt in range(6):
                try:
                    r = requests.get(
                        f"{OPENAQ_BASE}/sensors/{sensor_id}/hours",
                        headers=headers,
                        params=params,
                        timeout=45,
                    )
                    if r.status_code == 429:
                        retry_after = r.headers.get("Retry-After")
                        wait = int(retry_after) if (retry_after and retry_after.isdigit()) else min(60, 10 * (attempt + 1))
                        print(f"    Rate limit (429) on sensor {sensor_id} ({chunk_from[:10]}), sleeping {wait}s (attempt {attempt+1}/6)...")
                        time.sleep(wait)
                        continue
                    if r.status_code in (408, 500, 502, 503, 504):
                        wait = min(30, 4 * (attempt + 1))
                        print(f"    Transient {r.status_code} on sensor {sensor_id} ({chunk_from[:10]}), retrying in {wait}s (attempt {attempt+1}/6)...")
                        time.sleep(wait)
                        continue
                    r.raise_for_status()
                    resp = r
                    break
                except requests.RequestException as exc:
                    wait = min(30, 4 * (attempt + 1))
                    if attempt == 5:
                        print(f"    Warning: failed chunk {chunk_from[:10]}..{chunk_to[:10]} for sensor {sensor_id}: {exc}")
                        break
                    time.sleep(wait)

            if resp is None:
                break

            items = resp.json().get("results", [])
            if not items:
                break

            for item in items:
                ts, fval = _extract_ts_and_val(item)
                if ts is not None and fval is not None:
                    rows.append({
                        "station_name": station_name,
                        "sensor_id": sensor_id,
                        "timestamp": ts,
                        "pm25": fval,
                    })

            if len(items) < 1000:
                break
            page += 1
            time.sleep(0.5)

    df = pd.DataFrame(rows)
    if not df.empty:
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True).dt.floor("1h")
        df = df.groupby(["station_name", "sensor_id", "timestamp"], as_index=False)["pm25"].mean()
        df = df.sort_values("timestamp")
    return df

def fetch_weather_archive(stations_df: pd.DataFrame, start_date: str, end_date: str) -> pd.DataFrame:
    frames = []
    unique_st = stations_df[["station_name", "lat", "lon"]].dropna().drop_duplicates(subset=["station_name"])
    for _, row in unique_st.iterrows():
        params = {
            "latitude": row["lat"],
            "longitude": row["lon"],
            "start_date": start_date,
            "end_date": end_date,
            "hourly": ",".join(WEATHER_VARS),
            "timezone": "UTC",
        }
        resp = requests.get(ARCHIVE_BASE, params=params, timeout=60)
        resp.raise_for_status()
        hourly = resp.json().get("hourly", {})
        w_df = pd.DataFrame(hourly)
        w_df["timestamp"] = pd.to_datetime(w_df["time"], utc=True)
        w_df["station_name"] = row["station_name"]
        w_df = w_df.drop(columns=["time"])
        frames.append(w_df)
        time.sleep(0.5)

    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--city", default="jaipur")
    parser.add_argument("--config", default="configs/cities.json")
    parser.add_argument("--start-date", default="2023-11-01")
    parser.add_argument("--end-date", default="2026-11-26")
    parser.add_argument("--out-dir", default="data")
    parser.add_argument("--api-key", default=os.getenv("OPENAQ_API_KEY", ""))
    parser.add_argument("--stations-file", default="")
    args = parser.parse_args()

    if not args.api_key:
        raise ValueError("Missing OpenAQ API key. Set OPENAQ_API_KEY env var or pass --api-key.")

    cfg = json.loads(Path(args.config).read_text())[args.city]
    out_dir = Path(args.out_dir) / args.city
    out_dir.mkdir(parents=True, exist_ok=True)

    station_names = None
    if args.stations_file and Path(args.stations_file).exists():
        st_ref = pd.read_parquet(args.stations_file)
        if "station_name" in st_ref.columns:
            station_names = st_ref["station_name"].dropna().unique().tolist()

    sensors_df = discover_pm25_sensors(cfg["bbox"], args.api_key, station_names)
    if sensors_df.empty:
        raise RuntimeError(f"No PM2.5 sensors discovered for {args.city}.")
    sensors_df.to_parquet(out_dir / "sensors_meta.parquet", index=False)
    print(f"Discovered {len(sensors_df)} PM2.5 sensors for {cfg['name']}.")

    start_iso = f"{args.start_date}T00:00:00Z"
    end_iso = f"{args.end_date}T23:59:59Z"

    parts_dir = out_dir / "sensor_parts"
    parts_dir.mkdir(parents=True, exist_ok=True)

    pm_parts = []
    for _, srow in sensors_df.iterrows():
        sid = int(srow["sensor_id"])
        sname = str(srow["station_name"]).strip()
        part_file = parts_dir / f"sensor_{sid}.parquet"

        if part_file.exists():
            part = pd.read_parquet(part_file)
            if part.empty or "pm25" not in part.columns or part["pm25"].notna().sum() == 0:
                part = fetch_sensor_hours(sid, sname, args.start_date, args.end_date, args.api_key)
                if not part.empty:
                    part.to_parquet(part_file, index=False)
            print(f"  {sname} (sensor {sid}): {len(part)} hourly rows")
        else:
            part = fetch_sensor_hours(sid, sname, args.start_date, args.end_date, args.api_key)
            if not part.empty:
                part.to_parquet(part_file, index=False)
            print(f"  {sname} (sensor {sid}): fetched {len(part)} hourly rows")

        if not part.empty and "pm25" in part.columns and part["pm25"].notna().sum() > 0:
            pm_parts.append(part)

    if not pm_parts:
        raise RuntimeError(
            "No valid PM2.5 rows were retrieved from OpenAQ. Check OPENAQ_API_KEY, rate limits, or sensor availability."
        )

    pm_df = pd.concat(pm_parts, ignore_index=True)
    pm_df["station_name"] = pm_df["station_name"].astype(str).str.strip()
    pm_df["timestamp"] = pd.to_datetime(pm_df["timestamp"], utc=True).dt.floor("1h")
    pm_df = pm_df.groupby(["station_name", "timestamp"], as_index=False)["pm25"].mean()
    pm_df.to_parquet(out_dir / "pm25_3yr.parquet", index=False)

    weather_df = fetch_weather_archive(sensors_df, args.start_date, args.end_date)
    if not weather_df.empty:
        weather_df["station_name"] = weather_df["station_name"].astype(str).str.strip()
        weather_df["timestamp"] = pd.to_datetime(weather_df["timestamp"], utc=True).dt.floor("1h")
        weather_df = weather_df.drop_duplicates(subset=["station_name", "timestamp"])
    weather_df.to_parquet(out_dir / "weather_3yr.parquet", index=False)

    coords_df = sensors_df[["station_name", "lat", "lon"]].copy()
    coords_df["station_name"] = coords_df["station_name"].astype(str).str.strip()
    coords_df = coords_df.dropna(subset=["lat", "lon"]).drop_duplicates(subset=["station_name"])

    if not weather_df.empty:
        merged = pd.merge(pm_df, weather_df, on=["station_name", "timestamp"], how="left")
    else:
        merged = pm_df.copy()

    merged = pd.merge(merged, coords_df, on="station_name", how="left")
    merged = merged.dropna(subset=["pm25"]).sort_values(["station_name", "timestamp"]).reset_index(drop=True)

    if merged.empty or merged["pm25"].notna().sum() == 0:
        raise RuntimeError("Merged dataset ended up with 0 non-null PM2.5 rows.")

    merged.to_parquet(out_dir / "raw_3yr_merged.parquet", index=False)
    print(
        f"Saved merged 3-year dataset: {merged.shape} | "
        f"active stations: {merged['station_name'].nunique()} | "
        f"non-null pm25: {merged['pm25'].notna().sum()}"
    )


if __name__ == "__main__":
    main()