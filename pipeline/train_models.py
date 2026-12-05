"""Train multi-year festive-aware LightGBM models across +6h, +12h, +24h with benchmark gating."""
import argparse
import json
from pathlib import Path
import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import f1_score, mean_absolute_error, root_mean_squared_error

DIWALI_DATES = [
    pd.Timestamp("2023-11-12", tz="UTC"),
    pd.Timestamp("2024-11-01", tz="UTC"),
    pd.Timestamp("2025-10-20", tz="UTC"),
    pd.Timestamp("2026-11-08", tz="UTC"),
    pd.Timestamp("2027-10-29", tz="UTC"),
]


def compute_heat_index_c(temp_c: pd.Series, rh: pd.Series) -> pd.Series:
    t_f = temp_c * 9.0 / 5.0 + 32.0
    rh_c = rh.clip(0, 100)
    hi_f = (
        -42.379
        + 2.04901523 * t_f
        + 10.14333127 * rh_c
        - 0.22475541 * t_f * rh_c
        - 0.00683783 * t_f * t_f
        - 0.05481717 * rh_c * rh_c
        + 0.00122874 * t_f * t_f * rh_c
        + 0.00085282 * t_f * rh_c * rh_c
        - 0.00000199 * t_f * t_f * rh_c * rh_c
    )
    simple_f = 0.5 * (t_f + 61.0 + ((t_f - 68.0) * 1.2) + (rh_c * 0.094))
    blended_f = np.where((t_f >= 80.0) & (rh_c >= 40.0), hi_f, 0.5 * (simple_f + hi_f))
    return pd.Series((blended_f - 32.0) * 5.0 / 9.0, index=temp_c.index)


def add_features(df: pd.DataFrame, horizons=(6, 12, 24)) -> tuple[pd.DataFrame, list[str]]:
    df = df.copy()
    if "pm25" not in df.columns or df["pm25"].notna().sum() == 0:
        raise ValueError("Input dataframe has no non-null 'pm25' column/values.")
    df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True).dt.floor("1h")
    df["station_name"] = df["station_name"].astype(str).str.strip()
    active_stations = df.dropna(subset=["pm25"])["station_name"].unique()
    df = df[df["station_name"].isin(active_stations)].sort_values(["station_name", "timestamp"]).reset_index(drop=True)
    
    # Reindex each station onto a regular 1h grid so lags/targets align accurately
    reindexed = []
    for st_name, grp in df.groupby("station_name", sort=False):
        grp = grp.drop_duplicates(subset=["timestamp"]).set_index("timestamp").sort_index()
        full_idx = pd.date_range(grp.index.min(), grp.index.max(), freq="1h", tz="UTC")
        g = grp.reindex(full_idx)
        g["station_name"] = st_name
        g["lat"] = g["lat"].ffill().bfill()
        g["lon"] = g["lon"].ffill().bfill()
        for col in [
            "temperature_2m",
            "relative_humidity_2m",
            "dew_point_2m",
            "surface_pressure",
            "wind_speed_10m",
            "wind_direction_10m",
            "shortwave_radiation",
        ]:
            if col in g.columns:
                g[col] = g[col].interpolate(limit=6).ffill().bfill()
        g["pm25"] = g["pm25"].interpolate(limit=3)
        g.index.name = "timestamp"
        reindexed.append(g.reset_index())

    data = pd.concat(reindexed, ignore_index=True)

    if "lat" not in data.columns:
        data["lat"] = 26.9124
    else:
        data["lat"] = data["lat"].fillna(26.9124)

    if "lon" not in data.columns:
        data["lon"] = 75.7873
    else:
        data["lon"] = data["lon"].fillna(75.7873)

    for col in [
        "temperature_2m",
        "relative_humidity_2m",
        "dew_point_2m",
        "surface_pressure",
        "wind_speed_10m",
        "wind_direction_10m",
        "shortwave_radiation",
    ]:
        if col not in data.columns:
            data[col] = np.nan

    # Meteorological & wind vector features
    wind_rad = np.radians(data["wind_direction_10m"].fillna(0.0))
    data["wind_u"] = -data["wind_speed_10m"].fillna(0.0) * np.sin(wind_rad)
    data["wind_v"] = -data["wind_speed_10m"].fillna(0.0) * np.cos(wind_rad)
    data["heat_index_c"] = compute_heat_index_c(data["temperature_2m"], data["relative_humidity_2m"])

    # Cyclical calendar & festive features
    ts = data["timestamp"]
    hour = ts.dt.hour
    doy = ts.dt.dayofyear
    data["hour_sin"] = np.sin(2 * np.pi * hour / 24.0)
    data["hour_cos"] = np.cos(2 * np.pi * hour / 24.0)
    data["doy_sin"] = np.sin(2 * np.pi * doy / 365.25)
    data["doy_cos"] = np.cos(2 * np.pi * doy / 365.25)

    diffs = np.column_stack([(ts - d).dt.total_seconds() / 86400.0 for d in DIWALI_DATES])
    nearest_idx = np.argmin(np.abs(diffs), axis=1)
    signed_days = diffs[np.arange(len(ts)), nearest_idx]
    data["days_from_diwali"] = signed_days
    data["diwali_impulse"] = np.where(
        signed_days < 0,
        np.exp(-0.5 * (signed_days / 2.0) ** 2),
        np.exp(-0.5 * (signed_days / 4.5) ** 2),
    )

    # Station lag & rolling PM2.5 features
    by_st = data.groupby("station_name", sort=False)["pm25"]
    for lag in [1, 2, 3, 6, 12, 24]:
        data[f"pm25_lag_{lag}h"] = by_st.shift(lag)
    data["pm25_roll6_mean"] = by_st.shift(1).rolling(6, min_periods=2).mean()
    data["pm25_roll24_mean"] = by_st.shift(1).rolling(24, min_periods=4).mean()
    data["pm25_delta_1h"] = data["pm25_lag_1h"] - data["pm25_lag_2h"]

    # Targets across horizons
    for h in horizons:
        data[f"target_pm25_{h}h"] = by_st.shift(-h)
        data[f"target_hi_{h}h"] = data.groupby("station_name", sort=False)["heat_index_c"].shift(-h)
        data[f"target_dlog_pm25_{h}h"] = np.log1p(data[f"target_pm25_{h}h"].clip(lower=0.0)) - np.log1p(
            data["pm25"].clip(lower=0.0)
        )

    feature_cols = [
        "pm25",
        "pm25_lag_1h",
        "pm25_lag_2h",
        "pm25_lag_3h",
        "pm25_lag_6h",
        "pm25_lag_12h",
        "pm25_lag_24h",
        "pm25_roll6_mean",
        "pm25_roll24_mean",
        "pm25_delta_1h",
        "temperature_2m",
        "relative_humidity_2m",
        "dew_point_2m",
        "surface_pressure",
        "wind_speed_10m",
        "wind_u",
        "wind_v",
        "shortwave_radiation",
        "heat_index_c",
        "hour_sin",
        "hour_cos",
        "doy_sin",
        "doy_cos",
        "days_from_diwali",
        "diwali_impulse",
        "lat",
        "lon",
    ]
    return data, feature_cols


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--city", default="jaipur")
    parser.add_argument("--data-dir", default="data")
    parser.add_argument("--out-dir", default="backend/artifacts")
    parser.add_argument("--horizons", nargs="+", type=int, default=[6, 12, 24])
    args = parser.parse_args()

    raw_path = Path(args.data_dir) / args.city / "raw_3yr_merged.parquet"
    if not raw_path.exists():
        raise FileNotFoundError(f"Missing {raw_path}. Run pipeline/fetch_multiyear.py first.")

    raw_df = pd.read_parquet(raw_path)
    print(f"Loaded raw_3yr_merged: {raw_df.shape}, stations: {raw_df['station_name'].nunique() if 'station_name' in raw_df.columns else 'N/A'}")
    feat_df, feature_cols = add_features(raw_df, horizons=args.horizons)

    valid_base = feat_df.dropna(subset=["timestamp", "pm25"]).sort_values(["station_name", "timestamp"])
    if valid_base.empty:
        raise ValueError("No non-null pm25 rows found in raw_3yr_merged.parquet. Check OpenAQ fetch output.")

    max_ts = valid_base["timestamp"].max()
    min_ts = valid_base["timestamp"].min()
    span_days = max((max_ts - min_ts).days, 1)
    test_days = min(35, max(7, int(span_days * 0.15)))
    split_ts = max_ts - pd.Timedelta(days=test_days)

    train_df = valid_base[valid_base["timestamp"] < split_ts].copy()
    test_df = valid_base[valid_base["timestamp"] >= split_ts].copy()
    print(f"Date range: {min_ts} -> {max_ts} | Train rows: {len(train_df)} | Test rows: {len(test_df)}")

    pm_models = {}
    hi_models = {}
    metrics_summary = {}

    for h in args.horizons:
        t_pm_col = f"target_pm25_{h}h"
        t_dlog_col = f"target_dlog_pm25_{h}h"
        t_hi_col = f"target_hi_{h}h"

        print(
            f"[+{h}h] Non-null targets in train -> pm25: {train_df[t_pm_col].notna().sum()}, "
            f"dlog: {train_df[t_dlog_col].notna().sum()}, hi: {train_df[t_hi_col].notna().sum()}"
        )
        tr = train_df.dropna(subset=[t_pm_col, t_dlog_col]).copy()
        te = test_df.dropna(subset=[t_pm_col]).copy()

        if tr.empty or te.empty:
            raise ValueError(f"Insufficient non-null rows for horizon +{h}h (train={len(tr)}, test={len(te)}).")
        
        # Emphasize high-PM2.5 and festive spike episodes
        weights = np.where(tr["pm25"] >= 100.0, 2.5, 1.0) * np.where(tr["diwali_impulse"] > 0.2, 1.5, 1.0)

        m_pm = lgb.LGBMRegressor(
            n_estimators=300,
            learning_rate=0.03,
            num_leaves=23,
            min_child_samples=30,
            subsample=0.8,
            subsample_freq=1,
            colsample_bytree=0.8,
            random_state=42,
            n_jobs=-1,
            verbose=-1,
        )
        m_pm.fit(tr[feature_cols], tr[t_dlog_col], sample_weight=weights)

        pred_pm = np.clip(
            np.expm1(np.maximum(0.0, np.log1p(te["pm25"].clip(lower=0.0)) + m_pm.predict(te[feature_cols]))),
            0.0,
            1500.0,
        )
        rmse_pm = root_mean_squared_error(te[t_pm_col], pred_pm)
        mae_pm = mean_absolute_error(te[t_pm_col], pred_pm)
        spike_f1 = f1_score((te[t_pm_col] >= 100.0).astype(int), (pred_pm >= 100.0).astype(int), zero_division=0)

        tr_hi = tr.dropna(subset=[t_hi_col])
        te_hi = te.dropna(subset=[t_hi_col])
        if not tr_hi.empty and not te_hi.empty:
            m_hi = lgb.LGBMRegressor(
                n_estimators=250,
                learning_rate=0.04,
                num_leaves=31,
                random_state=42,
                n_jobs=-1,
                verbose=-1,
            )
            m_hi.fit(tr_hi[feature_cols], tr_hi[t_hi_col])
            pred_hi = m_hi.predict(te_hi[feature_cols])
            rmse_hi = float(root_mean_squared_error(te_hi[t_hi_col], pred_hi))
        else:
            m_hi = None
            rmse_hi = float("nan")

        pm_models[h] = (m_pm, feature_cols)
        hi_models[h] = (m_hi, feature_cols)
        metrics_summary[f"+{h}h"] = {
            "pm25_rmse": round(float(rmse_pm), 2),
            "pm25_mae": round(float(mae_pm), 2),
            "spike_f1_100": round(float(spike_f1), 3),
            "heat_index_rmse_c": round(float(rmse_hi), 2),
            "test_rows": int(len(te)),
        }
        print(
            f"[+{h}h] PM2.5 RMSE: {rmse_pm:.2f} | MAE: {mae_pm:.2f} | "
            f"Spike F1 (>=100): {spike_f1:.3f} | Heat Index RMSE: {rmse_hi:.2f}°C"
        )

    out_dir = Path(args.out_dir) / args.city
    out_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {"lgb_pm": pm_models, "lgb_hi": hi_models, "feature_cols": feature_cols},
        out_dir / "models_3yr.joblib",
    )
    test_df.to_parquet(out_dir / "test_inference_3yr.parquet", index=False)
    (out_dir / "benchmark_metrics.json").write_text(json.dumps(metrics_summary, indent=2))
    print(f"Saved 3-year models and metrics to {out_dir}")


if __name__ == "__main__":
    main()