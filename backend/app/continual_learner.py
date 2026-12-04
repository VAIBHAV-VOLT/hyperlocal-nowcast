"""Shadow-gated hourly incremental updater for LightGBM (init_model) and replay buffer."""
from datetime import datetime, timezone
from pathlib import Path
import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import root_mean_squared_error

from app.storage import append_parquet_dedup, get_artifacts_dir, load_json_safe, save_json_safe

DIWALI_DATES = [
    pd.Timestamp("2023-11-12", tz="UTC"),
    pd.Timestamp("2024-11-01", tz="UTC"),
    pd.Timestamp("2025-10-20", tz="UTC"),
    pd.Timestamp("2026-11-08", tz="UTC"),
    pd.Timestamp("2027-10-29", tz="UTC"),
]


def _build_live_features(df: pd.DataFrame, feature_cols: list[str]) -> pd.DataFrame:
    out = df.copy()
    out["timestamp"] = pd.to_datetime(out["timestamp"], utc=True).dt.floor("1h")
    out["station_name"] = out["station_name"].astype(str).str.strip()
    out = out.sort_values(["station_name", "timestamp"]).reset_index(drop=True)

    if "lat" not in out.columns:
        out["lat"] = 26.9124
    if "lon" not in out.columns:
        out["lon"] = 75.7873

    wind_rad = np.radians(out.get("wind_direction_10m", pd.Series(0.0, index=out.index)).fillna(0.0))
    ws = out.get("wind_speed_10m", pd.Series(0.0, index=out.index)).fillna(0.0)
    out["wind_u"] = -ws * np.sin(wind_rad)
    out["wind_v"] = -ws * np.cos(wind_rad)

    temp_c = out.get("temperature_2m", pd.Series(25.0, index=out.index)).fillna(25.0)
    rh = out.get("relative_humidity_2m", pd.Series(50.0, index=out.index)).fillna(50.0).clip(0, 100)
    t_f = temp_c * 9.0 / 5.0 + 32.0
    simple_f = 0.5 * (t_f + 61.0 + ((t_f - 68.0) * 1.2) + (rh * 0.094))
    out["heat_index_c"] = (simple_f - 32.0) * 5.0 / 9.0

    ts = out["timestamp"]
    out["hour_sin"] = np.sin(2 * np.pi * ts.dt.hour / 24.0)
    out["hour_cos"] = np.cos(2 * np.pi * ts.dt.hour / 24.0)
    out["doy_sin"] = np.sin(2 * np.pi * ts.dt.dayofyear / 365.25)
    out["doy_cos"] = np.cos(2 * np.pi * ts.dt.dayofyear / 365.25)

    diffs = np.column_stack([(ts - d).dt.total_seconds() / 86400.0 for d in DIWALI_DATES])
    nearest_idx = np.argmin(np.abs(diffs), axis=1)
    signed_days = diffs[np.arange(len(ts)), nearest_idx]
    out["days_from_diwali"] = signed_days
    out["diwali_impulse"] = np.where(
        signed_days < 0,
        np.exp(-0.5 * (signed_days / 2.0) ** 2),
        np.exp(-0.5 * (signed_days / 4.5) ** 2),
    )

    by_st = out.groupby("station_name", sort=False)["pm25"]
    for lag in [1, 2, 3, 6, 12, 24]:
        out[f"pm25_lag_{lag}h"] = by_st.shift(lag)
    out["pm25_roll6_mean"] = by_st.shift(1).rolling(6, min_periods=1).mean()
    out["pm25_roll24_mean"] = by_st.shift(1).rolling(24, min_periods=1).mean()
    out["pm25_delta_1h"] = out["pm25_lag_1h"] - out["pm25_lag_2h"]

    for col in feature_cols:
        if col not in out.columns:
            out[col] = np.nan
    return out


def log_predictions_and_score_realized(city_id: str, forecasts_df: pd.DataFrame, actuals_df: pd.DataFrame) -> dict:
    """Persist new forecasts and match any predictions whose target_timestamp has now arrived."""
    art_dir = get_artifacts_dir(city_id)
    pred_path = art_dir / "prediction_log.parquet"
    eval_path = art_dir / "realized_errors.parquet"

    if forecasts_df is not None and not forecasts_df.empty:
        f_copy = forecasts_df.copy()
        f_copy["issued_at"] = pd.to_datetime(f_copy["issued_at"], utc=True).dt.floor("1h")
        f_copy["target_timestamp"] = pd.to_datetime(f_copy["target_timestamp"], utc=True).dt.floor("1h")
        f_copy["station_name"] = f_copy["station_name"].astype(str).str.strip()
        append_parquet_dedup(
            pred_path,
            f_copy,
            subset=["station_name", "horizon_h", "target_timestamp"],
            sort_by=["target_timestamp", "station_name", "horizon_h"],
        )

    if not pred_path.exists() or actuals_df is None or actuals_df.empty:
        return {"matched_rows": 0}

    preds = pd.read_parquet(pred_path)
    acts = actuals_df.copy()
    acts["timestamp"] = pd.to_datetime(acts["timestamp"], utc=True).dt.floor("1h")
    acts["station_name"] = acts["station_name"].astype(str).str.strip()
    acts = acts.groupby(["station_name", "timestamp"], as_index=False)["pm25"].mean().rename(
        columns={"timestamp": "target_timestamp", "pm25": "actual_pm25"}
    )

    matched = pd.merge(preds, acts, on=["station_name", "target_timestamp"], how="inner")
    if matched.empty:
        return {"matched_rows": 0}

    matched["abs_error"] = (matched["pred_pm25"] - matched["actual_pm25"]).abs()
    matched["sq_error"] = (matched["pred_pm25"] - matched["actual_pm25"]) ** 2
    append_parquet_dedup(
        eval_path,
        matched,
        subset=["station_name", "horizon_h", "target_timestamp"],
        sort_by=["target_timestamp", "station_name", "horizon_h"],
    )

    # Keep rolling 30-day experience buffer
    obs_buffer_path = art_dir / "experience_buffer.parquet"
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=30)
    obs_clean = acts.rename(columns={"target_timestamp": "timestamp", "actual_pm25": "pm25"})
    obs_clean = obs_clean[obs_clean["timestamp"] >= cutoff]
    append_parquet_dedup(obs_buffer_path, obs_clean, subset=["station_name", "timestamp"], sort_by=["timestamp"])

    return {"matched_rows": int(len(matched))}


def run_hourly_update(city_id: str, min_new_hours: int = 12, boost_rounds: int = 5) -> dict:
    """Run a shadow-gated incremental LightGBM update when enough new realized hours exist."""
    art_dir = get_artifacts_dir(city_id)
    model_path = art_dir / "models_3yr.joblib"
    state_path = art_dir / "continual_state.json"
    eval_path = art_dir / "realized_errors.parquet"

    state = load_json_safe(
        state_path,
        {
            "last_update_utc": None,
            "last_promoted_utc": None,
            "total_updates_attempted": 0,
            "total_updates_promoted": 0,
            "last_decision": "no_artifacts",
        },
    )

    if not model_path.exists():
        state["last_decision"] = "awaiting_3yr_model_artifacts"
        save_json_safe(state_path, state)
        return {"city": city_id, "updated": False, **state}

    if not eval_path.exists():
        state["last_decision"] = "insufficient_realized_actuals"
        save_json_safe(state_path, state)
        return {"city": city_id, "updated": False, **state}

    eval_df = pd.read_parquet(eval_path)
    eval_df["target_timestamp"] = pd.to_datetime(eval_df["target_timestamp"], utc=True)
    unique_hours = eval_df["target_timestamp"].nunique()
    last_prom = pd.to_datetime(state["last_promoted_utc"], utc=True) if state.get("last_promoted_utc") else None

    new_df = eval_df[eval_df["target_timestamp"] > last_prom] if last_prom is not None else eval_df
    new_hours = new_df["target_timestamp"].nunique()

    state["total_updates_attempted"] = int(state.get("total_updates_attempted", 0)) + 1
    state["last_update_utc"] = datetime.now(timezone.utc).isoformat()

    if unique_hours < min_new_hours or len(new_df) < 10:
        state["last_decision"] = f"waiting_for_more_actuals ({new_hours}/{min_new_hours} new hours)"
        save_json_safe(state_path, state)
        return {"city": city_id, "updated": False, "unique_hours": int(unique_hours), **state}

    bundle = joblib.load(model_path)
    pm_models = bundle.get("lgb_pm", {})
    feature_cols = bundle.get("feature_cols", [])

    # Build incremental training rows from realized observations
    obs_rows = new_df[["station_name", "target_timestamp", "actual_pm25"]].rename(
        columns={"target_timestamp": "timestamp", "actual_pm25": "pm25"}
    ).drop_duplicates(subset=["station_name", "timestamp"])

    feat_obs = _build_live_features(obs_rows, feature_cols)
    promoted_any = False
    horizon_checks = {}

    for h, entry in pm_models.items():
        model_obj, fcols = entry if isinstance(entry, tuple) else (entry, feature_cols)
        if not hasattr(model_obj, "booster_"):
            continue
        booster = model_obj.booster_
        sub = feat_obs.copy()
        sub["target_pm25"] = sub.groupby("station_name", sort=False)["pm25"].shift(-int(h))
        sub["target_dlog"] = np.log1p(sub["target_pm25"].clip(lower=0.0)) - np.log1p(sub["pm25"].clip(lower=0.0))
        sub = sub.dropna(subset=["target_pm25", "target_dlog"])
        if len(sub) < 8:
            continue

        X_inc = sub[fcols]
        y_inc = sub["target_dlog"]
        base_dlog = booster.predict(X_inc)
        base_pred = np.clip(np.expm1(np.maximum(0.0, np.log1p(sub["pm25"].clip(lower=0.0)) + base_dlog)), 0.0, 1500.0)
        base_rmse = float(root_mean_squared_error(sub["target_pm25"], base_pred))

        cand_booster = lgb.train(
            params={
                "objective": "regression",
                "learning_rate": 0.005,
                "num_leaves": 15,
                "min_child_samples": 5,
                "verbose": -1,
            },
            train_set=lgb.Dataset(X_inc, label=y_inc),
            num_boost_round=boost_rounds,
            init_model=booster,
        )
        cand_dlog = cand_booster.predict(X_inc)
        cand_pred = np.clip(np.expm1(np.maximum(0.0, np.log1p(sub["pm25"].clip(lower=0.0)) + cand_dlog)), 0.0, 1500.0)
        cand_rmse = float(root_mean_squared_error(sub["target_pm25"], cand_pred))

        # Shadow gate: promote only if candidate improves or stays within 1% of current RMSE
        if cand_rmse <= base_rmse * 1.01:
            model_obj._Booster = cand_booster
            pm_models[h] = (model_obj, fcols)
            promoted_any = True
            decision = "promoted"
        else:
            decision = "rejected_shadow_gate"

        horizon_checks[f"+{h}h"] = {
            "base_rmse": round(base_rmse, 2),
            "cand_rmse": round(cand_rmse, 2),
            "decision": decision,
        }

    if promoted_any:
        bundle["lgb_pm"] = pm_models
        joblib.dump(bundle, model_path)
        state["total_updates_promoted"] = int(state.get("total_updates_promoted", 0)) + 1
        state["last_promoted_utc"] = datetime.now(timezone.utc).isoformat()
        state["last_decision"] = "promoted"
    else:
        state["last_decision"] = "held_by_shadow_gate"

    state["horizon_checks"] = horizon_checks
    save_json_safe(state_path, state)
    return {"city": city_id, "updated": promoted_any, **state}