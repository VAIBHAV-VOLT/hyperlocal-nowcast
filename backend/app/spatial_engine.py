"""Hybrid inference and H3 spatial downscaling engine."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import joblib
import numpy as np
import pandas as pd

from app.continual_learner import DIWALI_DATES, log_predictions_and_score_realized
from app.live_fetcher import fetch_live_inputs
from app.storage import get_artifacts_dir, load_json_safe, save_json_safe


def _haversine_km(lat1: float, lon1: float, lat2: np.ndarray, lon2: np.ndarray) -> np.ndarray:
    r = 6371.0
    p1 = np.radians(lat1)
    p2 = np.radians(lat2)
    dp = np.radians(lat2 - lat1)
    dl = np.radians(lon2 - lon1)
    a = np.sin(dp / 2.0) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2.0) ** 2
    return 2.0 * r * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def _h3_ring_geojson(h3_id: str) -> list[list[float]]:
    try:
        import h3
        boundary = h3.cell_to_boundary(h3_id)
        ring = [[float(lon), float(lat)] for lat, lon in boundary]
        if ring and ring[0] != ring[-1]:
            ring.append(ring[0])
        return ring
    except Exception:
        return []


def _prepare_station_feature_row(
    station_name: str,
    lat: float,
    lon: float,
    obs_df: pd.DataFrame,
    wx_df: pd.DataFrame,
    horizon_h: int,
    feature_cols: list[str],
) -> tuple[pd.DataFrame, float, datetime]:
    now_utc = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    target_ts = now_utc + timedelta(hours=horizon_h)

    st_obs = pd.DataFrame()
    if obs_df is not None and not obs_df.empty:
        st_obs = obs_df[obs_df["station_name"] == station_name].sort_values("timestamp")
        if st_obs.empty:
            st_obs = obs_df.sort_values("timestamp")

    latest_pm25 = float(st_obs["pm25"].iloc[-1]) if not st_obs.empty and st_obs["pm25"].notna().any() else 65.0
    pm_series = st_obs["pm25"].dropna().tail(24).tolist() if not st_obs.empty else [latest_pm25]

    def _lag(k: int) -> float:
        return float(pm_series[-k]) if len(pm_series) >= k else latest_pm25

    lag_1h = _lag(1)
    lag_2h = _lag(2)
    lag_3h = _lag(3)
    lag_6h = _lag(6)
    lag_12h = _lag(12)
    lag_24h = _lag(24)
    roll6 = float(np.mean(pm_series[-6:])) if pm_series else latest_pm25
    roll24 = float(np.mean(pm_series)) if pm_series else latest_pm25
    delta_1h = lag_1h - lag_2h

    # Pick weather row closest to target_ts
    wx_row = {}
    if wx_df is not None and not wx_df.empty:
        st_wx = wx_df[wx_df["station_name"] == station_name]
        if st_wx.empty:
            st_wx = wx_df
        st_wx = st_wx.copy()
        st_wx["ts_diff"] = (pd.to_datetime(st_wx["timestamp"], utc=True) - pd.Timestamp(target_ts)).abs()
        best = st_wx.sort_values("ts_diff").iloc[0]
        wx_row = best.to_dict()

    temp_c = float(wx_row.get("temperature_2m") if pd.notna(wx_row.get("temperature_2m")) else 26.0)
    rh = float(wx_row.get("relative_humidity_2m") if pd.notna(wx_row.get("relative_humidity_2m")) else 48.0)
    dew_c = float(wx_row.get("dew_point_2m") if pd.notna(wx_row.get("dew_point_2m")) else 14.0)
    pres = float(wx_row.get("surface_pressure") if pd.notna(wx_row.get("surface_pressure")) else 965.0)
    ws = float(wx_row.get("wind_speed_10m") if pd.notna(wx_row.get("wind_speed_10m")) else 3.2)
    wd = float(wx_row.get("wind_direction_10m") if pd.notna(wx_row.get("wind_direction_10m")) else 270.0)
    sw = float(wx_row.get("shortwave_radiation") if pd.notna(wx_row.get("shortwave_radiation")) else 120.0)

    wind_rad = np.radians(wd)
    wind_u = -ws * np.sin(wind_rad)
    wind_v = -ws * np.cos(wind_rad)

    t_f = temp_c * 9.0 / 5.0 + 32.0
    simple_f = 0.5 * (t_f + 61.0 + ((t_f - 68.0) * 1.2) + (rh * 0.094))
    heat_index_c = float((simple_f - 32.0) * 5.0 / 9.0)

    ts_pd = pd.Timestamp(target_ts)
    hour_sin = float(np.sin(2 * np.pi * ts_pd.hour / 24.0))
    hour_cos = float(np.cos(2 * np.pi * ts_pd.hour / 24.0))
    doy_sin = float(np.sin(2 * np.pi * ts_pd.dayofyear / 365.25))
    doy_cos = float(np.cos(2 * np.pi * ts_pd.dayofyear / 365.25))

    diffs = [abs((ts_pd - d).total_seconds() / 86400.0) for d in DIWALI_DATES]
    nearest_idx = int(np.argmin(diffs))
    signed_days = float((ts_pd - DIWALI_DATES[nearest_idx]).total_seconds() / 86400.0)
    diwali_impulse = float(
        np.exp(-0.5 * (signed_days / 2.0) ** 2)
        if signed_days < 0
        else np.exp(-0.5 * (signed_days / 4.5) ** 2)
    )

    row_dict = {
        "pm25": latest_pm25,
        "pm25_lag_1h": lag_1h,
        "pm25_lag_2h": lag_2h,
        "pm25_lag_3h": lag_3h,
        "pm25_lag_6h": lag_6h,
        "pm25_lag_12h": lag_12h,
        "pm25_lag_24h": lag_24h,
        "pm25_roll6_mean": roll6,
        "pm25_roll24_mean": roll24,
        "pm25_delta_1h": delta_1h,
        "temperature_2m": temp_c,
        "relative_humidity_2m": rh,
        "dew_point_2m": dew_c,
        "surface_pressure": pres,
        "wind_speed_10m": ws,
        "wind_u": wind_u,
        "wind_v": wind_v,
        "shortwave_radiation": sw,
        "heat_index_c": heat_index_c,
        "hour_sin": hour_sin,
        "hour_cos": hour_cos,
        "doy_sin": doy_sin,
        "doy_cos": doy_cos,
        "days_from_diwali": signed_days,
        "diwali_impulse": diwali_impulse,
        "lat": float(lat),
        "lon": float(lon),
    }

    cols = feature_cols if feature_cols else list(row_dict.keys())
    x_df = pd.DataFrame([{c: row_dict.get(c, np.nan) for c in cols}])
    return x_df, heat_index_c, target_ts


def generate_city_nowcast(city_id: str, city_cfg: dict, horizon: int = 6, layer: str = "pm25") -> dict:
    art_dir = get_artifacts_dir(city_id)
    model_path = art_dir / "models_3yr.joblib"
    hex_path = art_dir / "hex_static.parquet"
    sensors_path = Path("data") / city_id / "sensors_meta.parquet"

    sensors_df = pd.read_parquet(sensors_path) if sensors_path.exists() else pd.DataFrame()
    live_bundle = fetch_live_inputs(city_cfg, sensors_df=sensors_df)
    obs_df = live_bundle.get("observations", pd.DataFrame())
    wx_df = live_bundle.get("forecast", pd.DataFrame())

    # Determine stations list from sensors_meta or fallback to city center
    station_records = []
    if not sensors_df.empty and "station_name" in sensors_df.columns:
        valid_s = sensors_df.dropna(subset=["station_name", "lat", "lon"]).drop_duplicates(subset=["station_name"])
        for _, r in valid_s.iterrows():
            station_records.append({
                "station_name": str(r["station_name"]).strip(),
                "lat": float(r["lat"]),
                "lon": float(r["lon"]),
            })

    if not station_records:
        c_lat, c_lon = city_cfg.get("center", [26.9124, 75.7873])
        station_records.append({
            "station_name": f"{city_cfg.get('name', city_id.title())} Central",
            "lat": float(c_lat),
            "lon": float(c_lon),
        })

    model_bundle = joblib.load(model_path) if model_path.exists() else {}
    pm_models = model_bundle.get("lgb_pm", {})
    hi_models = model_bundle.get("lgb_hi", {})
    feature_cols = model_bundle.get("feature_cols", [])

    pm_entry = pm_models.get(horizon) or pm_models.get(str(horizon))
    hi_entry = hi_models.get(horizon) or hi_models.get(str(horizon))

    now_utc = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    station_outputs = []
    pred_log_rows = []

    for st in station_records:
        sname = st["station_name"]
        slat = st["lat"]
        slon = st["lon"]

        x_df, base_hi, target_ts = _prepare_station_feature_row(
            sname, slat, slon, obs_df, wx_df, horizon, feature_cols
        )
        base_pm = float(x_df["pm25"].iloc[0]) if "pm25" in x_df.columns and pd.notna(x_df["pm25"].iloc[0]) else 65.0

        if pm_entry is not None:
            m_pm, fcols = pm_entry if isinstance(pm_entry, tuple) else (pm_entry, feature_cols)
            dlog_hat = float(m_pm.predict(x_df[fcols])[0])
            pred_pm = float(np.clip(np.expm1(max(0.0, np.log1p(max(0.0, base_pm)) + dlog_hat)), 0.0, 1500.0))
        else:
            pred_pm = base_pm

        if hi_entry is not None:
            m_hi, fcols_hi = hi_entry if isinstance(hi_entry, tuple) else (hi_entry, feature_cols)
            pred_hi = float(m_hi.predict(x_df[fcols_hi])[0])
        else:
            pred_hi = base_hi

        station_outputs.append({
            "station_name": sname,
            "lat": slat,
            "lon": slon,
            "current_pm25": round(base_pm, 1),
            "pred_pm25": round(pred_pm, 1),
            "pred_heat_index_c": round(pred_hi, 1),
            "target_timestamp": target_ts.isoformat(),
        })
        pred_log_rows.append({
            "issued_at": now_utc,
            "target_timestamp": target_ts,
            "station_name": sname,
            "horizon_h": int(horizon),
            "pred_pm25": pred_pm,
        })

    if pred_log_rows:
        log_predictions_and_score_realized(city_id, pd.DataFrame(pred_log_rows), obs_df)

    # Downscale station predictions to H3 grid with urban micro-climate spatial gradients
    geojson_features = []
    if hex_path.exists():
        hex_df = pd.read_parquet(hex_path)
        st_lats = np.array([s["lat"] for s in station_outputs], dtype=float)
        st_lons = np.array([s["lon"] for s in station_outputs], dtype=float)
        st_pm = np.array([s["pred_pm25"] for s in station_outputs], dtype=float)
        st_hi = np.array([s["pred_heat_index_c"] for s in station_outputs], dtype=float)
        center_lat, center_lon = city_cfg.get("center", [26.9124, 75.7873])

        for _, hrow in hex_df.iterrows():
            h_id = str(hrow["h3_id"])
            h_lat = float(hrow["lat"])
            h_lon = float(hrow["lon"])
            dists = np.maximum(_haversine_km(h_lat, h_lon, st_lats, st_lons), 0.25)
            weights = 1.0 / (dists ** 2)
            w_sum = np.sum(weights)

            base_pm_hex = float(np.sum(weights * st_pm) / w_sum)
            base_hi_hex = float(np.sum(weights * st_hi) / w_sum)

            dist_center_km = float(
                _haversine_km(float(center_lat), float(center_lon), np.array([h_lat]), np.array([h_lon]))[0]
            )
            urban_core_factor = float(np.exp(-0.5 * (dist_center_km / 6.5) ** 2))
            road_len = hrow.get("road_length_m", 0.0)
            ind_area = hrow.get("industrial_area_m2", 0.0)
            green_area = hrow.get("green_area_m2", 0.0)
            uh_raw = hrow.get("urban_heat_proxy", 0.0)

            road_boost = min(float(road_len if pd.notna(road_len) else 0.0) / 5000.0, 0.15)
            ind_boost = min(float(ind_area if pd.notna(ind_area) else 0.0) / 250000.0, 0.18)
            green_cool = min(float(green_area if pd.notna(green_area) else 0.0) / 250000.0, 0.15)
            uh_proxy = float(uh_raw if pd.notna(uh_raw) else 0.0)

            pm_multiplier = 1.0 + 0.16 * (urban_core_factor - 0.45) + road_boost + ind_boost - green_cool
            pm_val = max(0.0, base_pm_hex * pm_multiplier)
            hi_val = base_hi_hex + uh_proxy + 1.4 * (urban_core_factor - 0.4) - 1.2 * green_cool
            metric_val = pm_val if layer == "pm25" else hi_val

            ring = _h3_ring_geojson(h_id)
            if ring:
                geojson_features.append({
                    "type": "Feature",
                    "id": h_id,
                    "geometry": {"type": "Polygon", "coordinates": [ring]},
                    "properties": {
                        "h3_id": h_id,
                        "pm25": round(pm_val, 1),
                        "heat_index_c": round(hi_val, 1),
                        "value": round(metric_val, 1),
                    },
                })

    metrics = load_json_safe(art_dir / "benchmark_metrics.json", {})
    continual_state = load_json_safe(art_dir / "continual_state.json", {})

    return {
        "city": city_id,
        "city_name": city_cfg.get("name", city_id.title()),
        "horizon_hours": int(horizon),
        "layer": layer,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "target_timestamp": (now_utc + timedelta(hours=int(horizon))).isoformat(),
        "geojson": {"type": "FeatureCollection", "features": geojson_features},
        "stations": station_outputs,
        "benchmark_metrics": metrics.get(f"+{horizon}h", {}),
        "continual_learning": continual_state,
    }