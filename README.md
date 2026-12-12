# Unified Order Tracking API

A FastAPI-based internal service designed to provide unified order tracking across multiple courier partners.

## Project Overview

Adds strict Pydantic v2 schemas (`Address`, `OrderItem`, `OrderCreate`) validating customer mobile numbers, 6-digit Indian PIN codes, SKU line items, and PREPAID vs COD payment totals.

## Technology Stack

- Python 3.11+
- FastAPI & Uvicorn
- Pydantic v2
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
        ├── main.py
        └── models.py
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


## Swagger Payload Preview (`OrderCreate` in `src/tracking_api/models.py`)

```json
{
  "customer_name": "Aarav Sharma",
  "phone": "9876543210",
  "address": {
    "line1": "42 MG Road, Indiranagar",
    "city": "Bengaluru",
    "pincode": "560038"
  },
  "items": [
    {
      "sku": "BOOK-FASTAPI-01",
      "qty": 2,
      "unit_price": "499.50"
    }
  ],
  "payment_mode": "COD",
  "cod_amount": "999.00"
}
```

## Current Milestone

### M2 - Pydantic Models and Validation

- Added `Address`, `OrderItem`, and `OrderCreate` schemas in `src/tracking_api/models.py`.
- Implemented cross-field `@model_validator` verifying `COD` totals and rejecting `cod_amount` on `PREPAID` orders.

## Code Quality Checks

```powershell
black --check .
ruff check .
mypy src
git diff --check
```
