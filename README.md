# Unified Order Tracking API

A FastAPI-based service providing unified order tracking across SwiftKart, BluePost, and DashLine.

## Project Overview

Implements milestones **M1–M8 and M10**: order management, strict Pydantic validation, domain exceptions, async courier fan-out, fake couriers + blocking demo, HMAC signed webhooks, request ID tracing middleware, readiness probing, and Docker support.

## Project Structure

```text
order-tracking-api-ashish/
├── Dockerfile
├── .dockerignore
├── .env.example
├── .gitignore
├── pyproject.toml
├── README.md
├── fake_couriers/
│   └── app.py
└── src/
    └── tracking_api/
        ├── __init__.py
        ├── blocking_demo.py
        ├── config.py
        ├── couriers.py
        ├── deps.py
        ├── errors.py
        ├── main.py
        ├── middleware.py
        ├── models.py
        ├── repository.py
        ├── services.py
        └── webhooks.py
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

## Running the Full Project Locally (4 Terminals: Main API + 3 Courier Servers)

To test multi-courier tracking (`GET /v1/orders/{order_id}/tracking`) and the blocking trap benchmark (`blocking_demo.py`) live, open **4 separate PowerShell terminals** in the project root folder:

### Terminal 1 — Main FastAPI Tracking API (Port `8000`)

```powershell
# Activate virtual environment and ensure .env exists
.\.venv\Scripts\Activate.ps1
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

# Start the main Order Tracking API server
python -m uvicorn tracking_api.main:app --host 127.0.0.1 --port 8000 --reload
```

- **Swagger UI:** `http://127.0.0.1:8000/docs`
- **Health / Readiness:** `http://127.0.0.1:8000/health` and `http://127.0.0.1:8000/ready`

### Terminal 2 — Fake Courier Server 1: SwiftKart (Port `8001`)

```powershell
.\.venv\Scripts\Activate.ps1
$env:COURIER_NAME="swiftkart"
$env:COURIER_DELAY_SECONDS="0.6"
$env:COURIER_FAILURE_RATE="0.0"
python -m uvicorn fake_couriers.app:app --host 127.0.0.1 --port 8001
```

### Terminal 3 — Fake Courier Server 2: BluePost (Port `8002`)

```powershell
.\.venv\Scripts\Activate.ps1
$env:COURIER_NAME="bluepost"
$env:COURIER_DELAY_SECONDS="0.6"
$env:COURIER_FAILURE_RATE="0.0"
python -m uvicorn fake_couriers.app:app --host 127.0.0.1 --port 8002
```

### Terminal 4 — Fake Courier Server 3: DashLine (Port `8003`)

```powershell
.\.venv\Scripts\Activate.ps1
$env:COURIER_NAME="dashline"
$env:COURIER_DELAY_SECONDS="0.6"
$env:COURIER_FAILURE_RATE="0.0"
python -m uvicorn fake_couriers.app:app --host 127.0.0.1 --port 8003
```

> **Quick Failure Simulation Tip:** To demo `X-Partial-Result: true`, stop Terminal 4 (or restart DashLine with `$env:COURIER_FAILURE_RATE="1.0"` or `$env:COURIER_DELAY_SECONDS="3.0"`) and re-run `GET /v1/orders/ORD-1001/tracking` in Swagger UI — SwiftKart and BluePost still succeed while DashLine appears in `errors`!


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


#### F. `POST /v1/webhooks/courier` — Signed Courier Webhook Ingestion

> Note: Webhooks authenticate with **`X-Signature`** (HMAC-SHA256 of exact raw request bytes), NOT `X-API-Key`.

- **Success Input (Valid HMAC Signature + Valid `WebhookEvent` JSON):**
  - **Header:** `X-Signature: sha256=<generated-hex-digest>`
  - **Request Body:**

```json
{"event_id":"evt-1001","awb":"ORD-1001","status":"IN_TRANSIT","occurred_at":"2026-12-16T10:45:00Z"}
```

  - **Success Output — New Event (`202 Accepted`):**

```json
{
  "accepted": true
}
```

  - **Success Output — Replayed Same `event_id` (`202 Accepted`, safely deduplicated):**

```json
{
  "accepted": true,
  "duplicate": true
}
```

- **Failed Input 1 (Missing or Tampered Signature):**
  - **Header:** `X-Signature: sha256=invalidhex0000` (or omit `X-Signature` completely)
  - **Error Output (`401 Unauthorized`):**

```json
{
  "error": {
    "code": "AUTHENTICATION_ERROR",
    "message": "Invalid or missing webhook signature.",
    "request_id": "req-a385933d4ed3"
  }
}
```

- **Failed Input 2 (Valid HMAC Signature, Invalid JSON Payload / Unsupported Status):**
  - **Header:** Valid `X-Signature` computed for the invalid body below:
  - **Request Body:**

```json
{"event_id":"","awb":"ORD-1001","status":"UNKNOWN_STATUS","occurred_at":""}
```

  - **Error Output (`422 Unprocessable Entity`):**

```json
{
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Request validation failed",
    "request_id": "req-7f5bcec138ea",
    "details": [
      {
        "field": "event_id",
        "issue": "String should have at least 1 character"
      },
      {
        "field": "status",
        "issue": "Input should be 'CREATED', 'CANCELLED', 'SHIPPED', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED' or 'FAILED'"
      }
    ]
  }
}
```

##### How to Test HMAC Webhook Directly Inside Swagger UI (`/docs`)

Because `POST /v1/webhooks/courier` computes HMAC-SHA256 over the **exact raw bytes** of the HTTP body (including whitespace and newlines), Swagger UI's Request Body text box and `$body` in PowerShell must match **byte-for-byte**:

1. **Generate the exact `X-Signature` matching Swagger UI's pre-filled 2-space formatted body (PowerShell):**

```powershell
$secret = "replace-with-your-webhook-secret"
$swaggerBody = @"
{
  "event_id": "evt-1001",
  "awb": "ORD-1001",
  "status": "IN_TRANSIT",
  "occurred_at": "2026-12-16T10:45:00Z"
}
"@ -replace "`r`n", "`n"

$bytes = [System.Text.Encoding]::UTF8.GetBytes($swaggerBody)
$hmac = [System.Security.Cryptography.HMACSHA256]::new([System.Text.Encoding]::UTF8.GetBytes($secret))
$hash = ($hmac.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") }) -join ""
"sha256=$hash"
```

2. Open **`http://127.0.0.1:8000/docs`** -> expand **`POST /v1/webhooks/courier`** -> **Try it out**.
3. Paste that generated `sha256=...` string into the **`X-Signature`** field.
4. Keep the pre-filled **Request body** JSON as-is (or paste compact single-line JSON matching a compact `$body` hash) -> click **Execute**.
   - First execution returns **`202 Accepted`**: `{"accepted": true}` (and updates `ORD-1001` to `IN_TRANSIT`).
   - Clicking **Execute** a second time with the same `event_id` returns **`202 Accepted`**: `{"accepted": true, "duplicate": true}`.
   - Changing `X-Signature` by 1 character returns **`401 Unauthorized`**.

##### Quick Terminal Test Alternative (PowerShell)

```powershell
$secret = "replace-with-your-webhook-secret"
$body = '{"event_id":"evt-1001","awb":"ORD-1001","status":"IN_TRANSIT","occurred_at":"2026-12-16T10:45:00Z"}'
$bytes = [System.Text.Encoding]::UTF8.GetBytes($body)
$hmac = [System.Security.Cryptography.HMACSHA256]::new([System.Text.Encoding]::UTF8.GetBytes($secret))
$hash = ($hmac.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") }) -join ""
$sig = "sha256=$hash"
Write-Host "X-Signature:" $sig

# Valid POST -> 202 Accepted
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/webhooks/courier" `
  -Headers @{ "X-Signature" = $sig } -ContentType "application/json" -Body $body
```


## Timing Evidence & Blocking Trap Benchmark (M6 & M7)

### M6 Sequential vs. Concurrent Fan-out (`COURIER_DELAY_SECONDS=0.6`)

| Pattern | Measured Total Duration (3 Couriers) | Outcome |
|---|---:|---|
| Sequential partner calls | `1.935s` | Sum of all three courier delays |
| Concurrent `asyncio.gather` (`CourierGateway`) | `0.719s` | Bounded by slowest courier (~`0.6s`) |

### M7 Blocking Trap Benchmark (`tracking_api.blocking_demo`)

With all 3 fake courier servers running in Terminals 2, 3, and 4 (`COURIER_DELAY_SECONDS=0.6`), run the benchmark:

```powershell
# Terminal A: .\.venv\Scripts\python.exe -m uvicorn tracking_api.blocking_demo:app --port 8011
# Terminal B: .\.venv\Scripts\python.exe -m tracking_api.blocking_demo
```

Measured local Windows results (`5` concurrent tracking requests across SwiftKart, BluePost, and DashLine):

| Approach | Total (s) | `/health` p95 (ms) | `/health` avg (ms) | `/health` max (ms) | Samples | Success |
|---|---:|---:|---:|---:|---:|---:|
| A. Direct sync client in `async def` | `47.246` | `42499.974` | `15750.805` | `47220.025` | `3` | `5/5` |
| B. Sync client via `asyncio.to_thread()` | `8.420` | `13.638` | `27.039` | `1770.818` | `106` | `5/5` |
| C. Native async `httpx.AsyncClient` | `2.824` | `298.461` | `110.523` | `1747.708` | `18` | `5/5` |

| Strategy | Behaviour Under Concurrent Load | Production Recommendation |
|---|---|---|
| A. Direct sync client inside `async def` | Blocks event loop thread; `/health` spikes | Never use sync I/O inside `async def` |
| B. Sync client via `asyncio.to_thread()` | Offloads blocking I/O to worker threadpool | Acceptable for legacy sync SDKs |
| C. Native `httpx.AsyncClient` + `asyncio.gather` | Non-blocking concurrent socket I/O (`2.824s`) | Production pattern used in M6 |


## Request Tracing & Docker (M10)

- `RequestContextMiddleware` attaches `X-Request-ID` and `X-Process-Time-ms` on every response.
- Readiness check: `GET /ready` verifies `http_client` and `repository`.
- Container build: `docker build -t order-tracking-api-ashish .`

## Code Quality Checks

```powershell
black --check .
ruff check .
mypy src
git diff --check
```
