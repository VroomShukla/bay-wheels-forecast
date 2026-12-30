# Minimal runtime image for the existing GBFS station-inventory collector.
# The collector uses only the Python standard library, so no pip install is needed.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Local data is excluded by .dockerignore. These empty directories are replaced
# by the persistent volume mounted at /app/data on Railway.
RUN mkdir -p /app/data/processed /app/data/raw/gbfs_snapshots

COPY app/__init__.py app/gbfs_client.py ./app/
COPY scripts/collect_station_snapshot.py scripts/audit_station_database.py ./scripts/

CMD ["python", "scripts/collect_station_snapshot.py"]
