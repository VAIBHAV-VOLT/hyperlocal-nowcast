from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
import json
from pathlib import Path

app = FastAPI(title="Hyper-Local Air & Heat Nowcast API", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

CITIES_PATH = Path("/app/configs/cities.json") if Path("/app/configs/cities.json").exists() else Path("configs/cities.json")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/v1/cities")
def list_cities():
    if not CITIES_PATH.exists():
        return {"cities": []}
    data = json.loads(CITIES_PATH.read_text())
    return {"cities": list(data.values())}


@app.get("/api/v1/nowcast/{city}")
def get_nowcast(city: str, horizon: int = 6, layer: str = "pm25"):
    return {
        "city": city,
        "horizon_hours": horizon,
        "layer": layer,
        "status": "ready_for_3yr_artifacts",
        "hexagons": [],
        "stations": [],
    }
