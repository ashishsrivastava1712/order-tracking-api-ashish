# Use official slim Python 3.11 base image for a small, reproducible runtime.
FROM python:3.11-slim

# Prevent .pyc creation, flush stdout/stderr immediately for container logs, and skip pip cache.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Copy packaging metadata and source package first to leverage Docker layer caching.
COPY pyproject.toml README.md ./
COPY src ./src

# Install runtime dependencies into the image.
RUN python -m pip install --upgrade pip && \
    python -m pip install .

# Copy simulated courier server used for local/demo multi-courier testing.
COPY fake_couriers ./fake_couriers

# Run as a non-root user (appuser) for container security best practices.
RUN useradd --create-home --uid 10001 appuser && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# Bind Uvicorn to 0.0.0.0 so requests reach the container on port 8000.
CMD ["uvicorn", "tracking_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
