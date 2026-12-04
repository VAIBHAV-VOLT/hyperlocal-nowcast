"""Persistence helpers for model artifacts, live error logs, and cached forecasts."""
import json
from pathlib import Path
import pandas as pd


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def get_artifacts_dir(city_id: str) -> Path:
    base = Path("/app/artifacts") if Path("/app/artifacts").exists() else Path("backend/artifacts")
    return ensure_dir(base / city_id)


def load_json_safe(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def save_json_safe(path: Path, payload) -> None:
    ensure_dir(path.parent)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def append_parquet_dedup(path: Path, new_df: pd.DataFrame, subset: list[str], sort_by: list[str] | None = None) -> pd.DataFrame:
    ensure_dir(path.parent)
    if new_df is None or new_df.empty:
        return pd.read_parquet(path) if path.exists() else pd.DataFrame()
    if path.exists():
        old_df = pd.read_parquet(path)
        combined = pd.concat([old_df, new_df], ignore_index=True)
    else:
        combined = new_df.copy()
    if subset:
        combined = combined.drop_duplicates(subset=subset, keep="last")
    if sort_by:
        combined = combined.sort_values(sort_by).reset_index(drop=True)
    combined.to_parquet(path, index=False)
    return combined