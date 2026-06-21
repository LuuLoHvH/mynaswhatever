FROM python:3.12-slim

LABEL maintainer="nas-panel"

RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Deps first (layer cache)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Backend
COPY server.py .

# Frontend (fallback — overridden by the volume mount in compose)
COPY frontend/ ./frontend/

EXPOSE 5000

CMD ["python", "-u", "server.py"]
