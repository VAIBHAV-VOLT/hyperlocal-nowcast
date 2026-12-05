FROM python:3.11-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY backend/app /app/app
COPY configs /app/configs
COPY backend/artifacts /app/artifacts
COPY data/jaipur/sensors_meta.parquet /app/data/jaipur/sensors_meta.parquet
COPY data/udaipur/sensors_meta.parquet /app/data/udaipur/sensors_meta.parquet

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-7860}"]