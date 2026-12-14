# Unified Order Tracking API

A FastAPI-based internal service designed to provide unified order tracking across multiple courier partners.

## Project Overview

Implements **M6 (Async Courier Fan-out)**: lifespan-managed `httpx.AsyncClient`, `asyncio.Semaphore`, and fault-tolerant `asyncio.gather(..., return_exceptions=True)`.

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
        ├── config.py
        ├── couriers.py
        ├── deps.py
        ├── errors.py
        ├── main.py
        ├── models.py
        ├── repository.py
        └── services.py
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


### Swagger UI (`/docs`) Sample Payloads — Order Endpoints (Success + Error Inputs)

1. Start the API and open **`http://127.0.0.1:8000/docs`**.
2. Click **Authorize** (top-right lock icon), enter **`key-123`** in `X-API-Key`, and click **Authorize**.

#### A. `POST /v1/orders` — Create Order

- **Success Input 1 (PREPAID Order JSON):**
  - **Header:** `X-API-Key: key-123` (via **Authorize** button when auth is enabled)
  - **Request Body:**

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
  "payment_mode": "PREPAID",
  "cod_amount": null
}
```

  - **Success Output (`201 Created` + header `Location: /v1/orders/ORD-1001`):**

```json
{
  "order_id": "ORD-1001",
  "status": "CREATED",
  "total": "999.00"
}
```

- **Success Input 2 (COD Order JSON — `cod_amount` MUST equal `sum(qty * unit_price)`):**

```json
{
  "customer_name": "Priya Verma",
  "phone": "9123456789",
  "address": {
    "line1": "18 Park Street",
    "city": "Kolkata",
    "pincode": "700016"
  },
  "items": [
    {
      "sku": "LAPTOP-STAND-02",
      "qty": 1,
      "unit_price": "1250.00"
    }
  ],
  "payment_mode": "COD",
  "cod_amount": "1250.00"
}
```

- **Failed Input 1 — Validation Error (Wrong phone, PIN, or mismatched `cod_amount`):**

```json
{
  "customer_name": "Priya Verma",
  "phone": "12345",
  "address": {
    "line1": "18 Park Street",
    "city": "Kolkata",
    "pincode": "012345"
  },
  "items": [
    {
      "sku": "LAPTOP-STAND-02",
      "qty": 1,
      "unit_price": "1250.00"
    }
  ],
  "payment_mode": "COD",
  "cod_amount": "500.00"
}
```

  - **Error Output (`422 Unprocessable Entity`):**

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request validation failed",
    "request_id": "req-84ba9f161217",
    "details": [
      {
        "field": "body.phone",
        "issue": "String should match pattern '^[6-9][0-9]{9}$'"
      },
      {
        "field": "body.address.pincode",
        "issue": "String should match pattern '^[1-9][0-9]{5}$'"
      }
    ]
  }
}
```

- **Failed Input 2 — Missing / Wrong API Key:**
  - Leave **Authorize** empty or send `X-API-Key: wrong-key`.
  - **Error Output (`401 Unauthorized` when M4+ security is enabled):**

```json
{
  "error": {
    "code": "AUTHENTICATION_ERROR",
    "message": "Invalid or missing API key.",
    "request_id": "req-b705f2b9228a"
  }
}
```

#### B. `GET /v1/orders/{order_id}` — Retrieve Full Order Details

- **Success Input:**
  - **Path Parameter:** `order_id` = `ORD-1001`
  - **Success Output (`200 OK`):**

```json
{
  "order_id": "ORD-1001",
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
  "payment_mode": "PREPAID",
  "cod_amount": null,
  "status": "CREATED",
  "total": "999.00"
}
```

- **Failed Input (Order Does Not Exist):**
  - **Path Parameter:** `order_id` = `ORD-9999`
  - **Error Output (`404 Not Found`):**

```json
{
  "error": {
    "code": "ORDER_NOT_FOUND",
    "message": "Order ORD-9999 not found",
    "request_id": "req-997b8a26990b"
  }
}
```

#### C. `GET /v1/orders` — List & Filter Orders

- **Success Input:**
  - **Query Parameters:** `status` = `CREATED`, `limit` = `10`, `offset` = `0`
  - **Success Output (`200 OK` + header `X-Total-Count: 1`):**

```json
[
  {
    "order_id": "ORD-1001",
    "status": "CREATED",
    "total": "999.00"
  }
]
```

- **Failed Input (Out-of-Range Pagination Parameters):**
  - **Query Parameters:** `limit` = `500` (allowed `1..100`) or `offset` = `-1` (must be `>= 0`)
  - **Error Output (`422 Unprocessable Entity`):**

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request validation failed",
    "request_id": "req-1d95f61e2b32",
    "details": [
      {
        "field": "query.limit",
        "issue": "Input should be less than or equal to 100"
      }
    ]
  }
}
```

#### D. `DELETE /v1/orders/{order_id}` — Cancel an Order

- **Success Input (Eligible `CREATED` Order):**
  - **Path Parameter:** `order_id` = `ORD-1002`
  - **Success Output:** `204 No Content` (empty response body).

- **Failed Input 1 (Order Already `IN_TRANSIT` via Webhook):**
  - **Path Parameter:** `order_id` = `ORD-1001` (after receiving `IN_TRANSIT` webhook)
  - **Error Output (`409 Conflict`):**

```json
{
  "error": {
    "code": "INVALID_ORDER_STATE",
    "message": "Cannot cancel an order with a shipment in transit.",
    "request_id": "req-2de16c432e1e"
  }
}
```

- **Failed Input 2 (Unknown Order ID):**
  - **Path Parameter:** `order_id` = `ORD-9999`
  - **Error Output (`404 Not Found`):**

```json
{
  "error": {
    "code": "ORDER_NOT_FOUND",
    "message": "Order ORD-9999 not found",
    "request_id": "req-e0f8d19289d7"
  }
}
```


#### E. `GET /v1/orders/{order_id}/tracking` — Concurrent Multi-Courier Tracking

Before testing this endpoint, start all 3 courier servers in separate PowerShell terminals:

```powershell
# Terminal 2 — SwiftKart (Port 8001)
$env:COURIER_NAME="swiftkart"
$env:COURIER_DELAY_SECONDS="0.6"
$env:COURIER_FAILURE_RATE="0.0"
python -m uvicorn fake_couriers.app:app --host 127.0.0.1 --port 8001

# Terminal 3 — BluePost (Port 8002)
$env:COURIER_NAME="bluepost"
$env:COURIER_DELAY_SECONDS="0.6"
$env:COURIER_FAILURE_RATE="0.0"
python -m uvicorn fake_couriers.app:app --host 127.0.0.1 --port 8002

# Terminal 4 — DashLine (Port 8003)
$env:COURIER_NAME="dashline"
$env:COURIER_DELAY_SECONDS="0.6"
$env:COURIER_FAILURE_RATE="0.0"
python -m uvicorn fake_couriers.app:app --host 127.0.0.1 --port 8003
```

Then create an order via `POST /v1/orders` (e.g. `ORD-1001`) before running this endpoint.

- **Success Input (All 3 Couriers Healthy):**
  - **Header:** `X-API-Key: key-123` | **Path Parameter:** `order_id` = `ORD-1001`
  - **Success Output (`200 OK`, header `X-Partial-Result: false`):**

```json
{
  "order_id": "ORD-1001",
  "results": [
    {
      "courier": "swiftkart",
      "status": "IN_TRANSIT",
      "last_update": "2026-12-16T10:30:00+00:00"
    },
    {
      "courier": "bluepost",
      "status": "IN_TRANSIT",
      "last_update": "2026-12-16T10:30:00+00:00"
    },
    {
      "courier": "dashline",
      "status": "IN_TRANSIT",
      "last_update": "2026-12-16T10:30:00+00:00"
    }
  ],
  "errors": [],
  "partial": false
}
```

- **Partial Failure Input (Courier Timeout or 503):**
  - Stop Terminal 4 (DashLine `8003`) OR start it with `$env:COURIER_DELAY_SECONDS="3.0"` / `$env:COURIER_FAILURE_RATE="1.0"`, then call `GET /v1/orders/ORD-1001/tracking`.
  - **Partial Output (`200 OK`, header `X-Partial-Result: true`):**

```json
{
  "order_id": "ORD-1001",
  "results": [
    {
      "courier": "swiftkart",
      "status": "IN_TRANSIT",
      "last_update": "2026-12-16T10:30:00+00:00"
    },
    {
      "courier": "bluepost",
      "status": "IN_TRANSIT",
      "last_update": "2026-12-16T10:30:00+00:00"
    }
  ],
  "errors": [
    {
      "courier": "dashline",
      "reason": "timeout after 2.0s"
    }
  ],
  "partial": true
}
```

- **Failed Input (Order ID Does Not Exist):**
  - **Path Parameter:** `order_id` = `ORD-9999`
  - **Error Output (`404 Not Found`):**

```json
{
  "error": {
    "code": "ORDER_NOT_FOUND",
    "message": "Order ORD-9999 not found",
    "request_id": "req-395b844774f3"
  }
}
```


## Current Milestone

### M6 - Async Courier Fan-out with Timeout Handling

- Added `CourierGateway` (`src/tracking_api/couriers.py`) with `asyncio.gather` and per-courier timeouts.

## Code Quality Checks

```powershell
black --check .
ruff check .
mypy src
git diff --check
```
