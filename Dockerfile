# ─── Stage 1: Build React frontend ──────────────────────────────────────────
FROM node:20-slim AS frontend-builder

WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci --prefer-offline

COPY frontend/ .
RUN npm run build
# Output lands in /app/backend/static (see vite.config.js outDir)


# ─── Stage 2: Python runtime ─────────────────────────────────────────────────
FROM python:3.11-slim

# System deps (needed for pandas/openpyxl native libs)
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend source
COPY backend/ .

# Copy built frontend into backend/static
COPY --from=frontend-builder /app/backend/static ./static

# Cloud Run expects the app to listen on $PORT (default 8080)
ENV PORT=8080

EXPOSE 8080

CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers 1
