# syntax=docker/dockerfile:1.7

# Stage 1: build the static web UI.
FROM node:22-alpine AS web
WORKDIR /web
COPY apps/web/package.json apps/web/package-lock.json* ./
RUN npm ci
COPY apps/web ./
ENV NEXT_PUBLIC_API_URL=""
RUN npm run build

# Stage 2: the API, serving the UI from /app/web/out.
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src
WORKDIR /app

COPY requirements.txt ./
RUN pip install -r requirements.txt

COPY src ./src
COPY --from=web /web/out ./web/out

RUN useradd --create-home --uid 10001 querylens \
    && chown -R querylens /app
USER querylens

EXPOSE 8000
CMD ["sh", "-c", "uvicorn querylens.api:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]