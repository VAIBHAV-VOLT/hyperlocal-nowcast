"""Hybrid inference and H3 spatial downscaling engine."""


def generate_city_nowcast(city_id: str, horizon: int = 6):
    return {"city": city_id, "horizon": horizon, "features": []}
