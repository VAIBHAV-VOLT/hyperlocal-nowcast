"""Fetches recent OpenAQ v3 hourly PM2.5 and Open-Meteo past+forecast weather."""


def fetch_live_inputs(city_cfg: dict):
    return {"city": city_cfg.get("city_id"), "observations": None, "forecast": None}
