# Unified Order Tracking API

A FastAPI-based internal service designed to provide unified order tracking across multiple courier partners.

## Project Overview

This service exposes clean REST endpoints for order lifecycle management, concurrent courier tracking aggregation, signed webhooks, and end-to-end request observability.

## Technology Stack

- Python 3.11+
- FastAPI & Uvicorn
- Pydantic
- Ruff, Black, Mypy

## Project Structure

```text
order-tracking-api-ashish/
├── .env.example
├── .gitignore
├── pyproject.toml
├── README.md
└── src/
    └── tracking_api/
        ├── __init__.py
        └── main.py
```

## Setup Instructions

### 1. Clone the repository

```powershell
git clone https://github.com/ashishsrivastava1712/order-tracking-api-ashish.git
cd order-tracking-api-ashish
```

### 2. Create and activate virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```powershell
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
```

## Run the Application (Terminal 1)

```powershell
.\.venv\Scripts\Activate.ps1
uvicorn tracking_api.main:app --host 127.0.0.1 --port 8000 --reload
```

- **Application URL:** `http://127.0.0.1:8000`
- **Swagger UI (`/docs`):** `http://127.0.0.1:8000/docs`
- **ReDoc (`/redoc`):** `http://127.0.0.1:8000/redoc`
- **OpenAPI Schema:** `http://127.0.0.1:8000/openapi.json`


## API Endpoints & Swagger Sample

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| `GET` | `/health` | Public | Verify service liveness and API version |

### `GET /health`

Open `http://127.0.0.1:8000/docs`, expand **`GET /health`**, click **Try it out** -> **Execute**.

```json
{
  "status": "ok",
  "version": "0.1.0"
}
```

## Current Milestone

### M1 - Minimal FastAPI Service

- Bootstrapped `src/tracking_api/main.py` FastAPI application.
- Implemented `GET /health` liveness endpoint.
- Configured `pyproject.toml` with Black, Ruff, and strict Mypy.

## Code Quality Checks

```powershell
black --check .
ruff check .
mypy src
git diff --check
```
