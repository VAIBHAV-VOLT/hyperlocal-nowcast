# Hyper-Local Urban Air Quality & Heat Island Nowcaster

Stage 2 full-stack architecture evolving from a single-year Jaipur prototype into a multi-year, festive-aware, multi-city, continually learning nowcasting system with a FastAPI backend and a React + Vite frontend.

## Structure
- `configs/cities.json`: City registry and spatial bounds.
- `pipeline/`: Offline multi-year data collection, city onboarding, and model training scripts.
- `backend/`: FastAPI service, live ingestion, continual learning updater, and H3 downscaler.
- `frontend/`: React + Vite + Tailwind interactive map and forecast dashboard.
