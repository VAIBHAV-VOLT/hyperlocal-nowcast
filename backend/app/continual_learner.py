"""Shadow-gated hourly incremental updater for LightGBM (init_model) and replay buffer."""


def run_hourly_update(city_id: str):
    return {"city": city_id, "updated": False, "reason": "awaiting_3yr_model_artifacts"}
