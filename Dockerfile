# syntax=docker/dockerfile:1.7
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src

WORKDIR /app

# Install dependencies from the pre-downloaded Linux wheels only. No network.
COPY requirements.txt ./
COPY wheels ./wheels
RUN pip install --no-index --find-links wheels -r requirements.txt

# Application source. Run from source via PYTHONPATH, so the project is never built.
COPY src ./src

# Run as an unprivileged user.
RUN useradd --create-home --uid 10001 querylens \
    && chown -R querylens /app
USER querylens

EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=10s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "querylens.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]