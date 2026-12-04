from pathlib import Path
import json
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.continual_learner import run_hourly_update
from app.spatial_engine import generate_city_nowcast
from app.storage import get_artifacts_dir, load_json_safe

app = FastAPI(title="Hyper-Local Air & Heat Nowcast API", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

CITIES_PATH = Path("/app/configs/cities.json") if Path("/app/configs/cities.json").exists() else Path("configs/cities.json")


def _load_cities() -> dict:
    if not CITIES_PATH.exists():
        return {}
    return json.loads(CITIES_PATH.read_text(encoding="utf-8"))


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/v1/cities")
def list_cities():
    cities = _load_cities()
    return {"cities": list(cities.values())}


@app.get("/api/v1/nowcast/{city}")
def get_nowcast(
    city: str,
    horizon: int = Query(default=6, ge=1, le=48),
    layer: str = Query(default="pm25", pattern="^(pm25|heat_index)$"),
):
    cities = _load_cities()
    city_key = city.lower()
    if city_key not in cities:
        raise HTTPException(status_code=404, detail=f"City '{city}' not found in registry.")
    return generate_city_nowcast(city_key, cities[city_key], horizon=horizon, layer=layer)


@app.get("/api/v1/stations/{city}")
def get_stations(city: str, horizon: int = Query(default=6, ge=1, le=48)):
    cities = _load_cities()
    city_key = city.lower()
    if city_key not in cities:
        raise HTTPException(status_code=404, detail=f"City '{city}' not found in registry.")
    payload = generate_city_nowcast(city_key, cities[city_key], horizon=horizon, layer="pm25")
    return {
        "city": city_key,
        "horizon_hours": horizon,
        "target_timestamp": payload["target_timestamp"],
        "stations": payload["stations"],
    }


@app.get("/api/v1/metrics/{city}")
def get_metrics(city: str):
    cities = _load_cities()
    city_key = city.lower()
    if city_key not in cities:
        raise HTTPException(status_code=404, detail=f"City '{city}' not found in registry.")
    art_dir = get_artifacts_dir(city_key)
    return {
        "city": city_key,
        "benchmark_metrics": load_json_safe(art_dir / "benchmark_metrics.json", {}),
        "continual_learning": load_json_safe(art_dir / "continual_state.json", {}),
    }


@app.post("/api/v1/retrain/{city}")
def trigger_retrain(city: str, min_new_hours: int = 12, boost_rounds: int = 5):
    cities = _load_cities()
    city_key = city.lower()
    if city_key not in cities:
        raise HTTPException(status_code=404, detail=f"City '{city}' not found in registry.")
    return run_hourly_update(city_key, min_new_hours=min_new_hours, boost_rounds=boost_rounds)