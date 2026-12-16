# Unified Order Tracking API

A FastAPI-based service that provides unified order tracking across multiple courier partners — SwiftKart, BluePost, and DashLine.

The service supports order lifecycle management, strict Pydantic v2 validation, API-key authentication, centralized domain error handling, asynchronous courier tracking fan-out, HMAC-SHA256 signed webhooks with background idempotency, Request ID correlation, structured logging, readiness checks, and Docker deployment.

## 1. Project Overview

This project implements milestones **M1–M8 and M10** (`M9` automated tests omitted per project scope).

### Implemented Features

- Create, retrieve, filter/paginate, and cancel orders (`/v1/orders`).
- Strict Pydantic v2 request validation (phone regex, 6-digit PIN regex, `PREPAID` vs `COD` total rules).
- Centralized exception handling returning one uniform JSON error envelope across `401`, `404`, `409`, `422`, and `500`.
- `X-API-Key` authentication protecting order endpoints, with Swagger UI Authorize button support.
- Concurrent multi-courier tracking fan-out (`httpx.AsyncClient` + `asyncio.gather`) with per-courier timeouts and partial-failure reporting.
- Configurable fake courier simulators (`fake_couriers/app.py`) and blocking-trap benchmark (`tracking_api.blocking_demo`).
- Raw-body HMAC-SHA256 signed webhook receiver (`POST /v1/webhooks/courier`) with background processing and duplicate `event_id` protection.
- Pure ASGI `RequestContextMiddleware` for `X-Request-ID`, `X-Process-Time-ms`, and structured `logging`.
- Separate `/health` (liveness) and `/ready` (readiness) probes.
- Non-root Docker image configuration (`Dockerfile` and `.dockerignore`).

## 2. Architecture and Folder Structure

```text
order-tracking-api-ashish/
├── Dockerfile
├── .dockerignore
├── .env.example
├── .gitignore
├── pyproject.toml
├── README.md
├── requirements-dev.txt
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

### Module Responsibilities

| File | Responsibility |
|---|---|
| `src/tracking_api/main.py` | FastAPI app wiring, `lifespan` HTTP client pool, `/health`, `/ready`, `/v1/orders*`, and `/v1/webhooks/courier` routes. |
| `src/tracking_api/config.py` | Typed environment configuration via `pydantic-settings` (`Settings`). |
| `src/tracking_api/models.py` | Pydantic validation and response schemas (`OrderCreate`, `OrderSummary`, `OrderResponse`, `TrackingResponse`, `WebhookEvent`). |
| `src/tracking_api/services.py` | `OrderService` business facade decoupling FastAPI endpoints from repository storage. |
| `src/tracking_api/repository.py` | In-memory order persistence, sequential IDs (`ORD-1001`), AWB lookup, state guards, and webhook `event_id` deduplication. |
| `src/tracking_api/deps.py` | Dependency injection providers (`get_repository`, `get_order_service`, `verify_api_key`, `get_http_client`). |
| `src/tracking_api/couriers.py` | Concurrent asynchronous courier fan-out via `httpx.AsyncClient`, `asyncio.Semaphore`, and `asyncio.gather`. |
| `src/tracking_api/errors.py` | Domain exceptions (`OrderNotFound`, `InvalidOrderState`) and centralized JSON error handlers. |
| `src/tracking_api/webhooks.py` | Timing-safe HMAC-SHA256 verification and crash-safe background task processing. |
| `src/tracking_api/middleware.py` | Pure ASGI middleware for `ContextVar` request ID propagation, response timing headers, and access logs. |
| `src/tracking_api/blocking_demo.py` | Isolated benchmark comparing sync blocking, `asyncio.to_thread()`, and native async `httpx`. |
| `fake_couriers/app.py` | Configurable fake courier API simulator with latency and failure rate controls. |

### Runtime Architecture

1. Request enters `RequestContextMiddleware` (`middleware.py`), which validates/generates `X-Request-ID`, binds it in `ContextVar`, and starts the `perf_counter()` timer.
2. Protected `/v1/orders*` routes authenticate `X-API-Key` through `verify_api_key` (`deps.py`).
3. Route handlers delegate operations to `OrderService` (`services.py`) -> `InMemoryOrderRepository` (`repository.py`).
4. Tracking calls query SwiftKart (`8001`), BluePost (`8002`), and DashLine (`8003`) concurrently via `CourierGateway` (`couriers.py`).
5. Webhook calls verify raw-body HMAC signatures via `webhooks.py` BEFORE parsing `WebhookEvent`, then enqueue background updates.
6. Every HTTP response emits `X-Request-ID`, `X-Process-Time-ms`, and one structured log line.

**Authentication distinction:**
- `/v1/orders*` routes require header `X-API-Key`.
- `/v1/webhooks/courier` requires header `X-Signature` (`sha256=<hex>`).
- `/health`, `/ready`, and `/docs` are public.

## 3. Requirements and Setup

Requirements:
- Python 3.11+
- `pip`
- Docker (optional, for container execution)

### First-Time Local Setup (PowerShell)

```powershell
git clone https://github.com/ashishsrivastava1712/order-tracking-api-ashish.git
cd order-tracking-api-ashish

python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements-dev.txt
Copy-Item .env.example .env
```

## 4. Environment Configuration

Verify your `.env` file in the repository root:

| Variable | Default | Purpose |
|---|---|---|
| `API_KEYS` | `key-123` | Comma-separated (or JSON list) allowed keys for `X-API-Key`. |
| `COURIER_TIMEOUT_SECONDS` | `2.0` | Per-courier HTTP timeout in seconds. |
| `WEBHOOK_SECRET` | `replace-with-your-webhook-secret` | Shared secret used to compute and verify HMAC-SHA256 `X-Signature`. |

## 5. Starting the Project (All 4 Terminals) & Opening Swagger Docs

Open **4 separate PowerShell terminals** inside `order-tracking-api-ashish` and run these exact commands (keep all 4 running during your demo):

### Terminal 1 — Main FastAPI Tracking API (Port `8000`)

```powershell
.\.venv\Scripts\Activate.ps1
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python -m uvicorn tracking_api.main:app --host 127.0.0.1 --port 8000 --reload
```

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

### Quick Pre-Check (Verify All 4 Ports Are Up)

In a **5th PowerShell terminal** (keep this 5th terminal open for running HMAC commands later):

```powershell
cd order-tracking-api-ashish
curl.exe -s http://127.0.0.1:8000/health
curl.exe -s http://127.0.0.1:8000/ready
curl.exe -s http://127.0.0.1:8001/health
curl.exe -s http://127.0.0.1:8002/health
curl.exe -s http://127.0.0.1:8003/health
```

### Open Interactive Swagger UI Docs

Open your browser to:

```text
http://127.0.0.1:8000/docs
```

Other generated documentation URLs:
- ReDoc: `http://127.0.0.1:8000/redoc`
- OpenAPI JSON Schema: `http://127.0.0.1:8000/openapi.json`

## 6. Step-by-Step Testing Guide for Live Review (Endpoints 1 to 8)

Follow **Steps 1 through 9 in exact order** in Swagger UI (`http://127.0.0.1:8000/docs`). Every endpoint includes **1 Success Input/Output** and **1+ Failed/Error Input/Output**.

---

### Step 1 — Test Liveness (`GET /health`)

1. Expand **`GET /health`** -> click **Try it out** -> click **Execute**.

- **Success Input:** None (public endpoint, no headers/body).
- **Expected Response (`200 OK`):**

```json
{
  "status": "ok",
  "version": "0.1.0"
}
```

- **Failed / Error Check (`POST /health` from Terminal 5 — unsupported HTTP method):**

```powershell
curl.exe -i -X POST http://127.0.0.1:8000/health
```

- **Expected Error Output (`405 Method Not Allowed`):**

```json
{
  "error": {
    "code": "HTTP_ERROR",
    "message": "Method Not Allowed",
    "request_id": "req-5a12bc9012ef"
  }
}
```

---

### Step 2 — Test Readiness (`GET /ready`)

1. Expand **`GET /ready`** -> click **Try it out** -> click **Execute**.

- **Success Input:** None (checks active `httpx.AsyncClient` and `InMemoryOrderRepository`).
- **Expected Response (`200 OK`):**

```json
{
  "status": "ready",
  "checks": {
    "http_client": "ok",
    "repository": "ok"
  }
}
```

- **Failed Condition (`503 Service Unavailable`):** If `app.state.http_client` is closed or not initialized during lifespan, `/ready` returns HTTP `503` with:

```json
{
  "status": "not_ready",
  "checks": {
    "http_client": "unavailable",
    "repository": "ok"
  }
}
```

---

### Step 3 — Authorize Protected Endpoints in Swagger UI (`X-API-Key`)

Before calling `/v1/orders*`:
1. Click the green **Authorize** button (top-right of Swagger UI).
2. Under `APIKeyHeader (apiKey)`, enter:

```text
key-123
```

3. Click **Authorize**, then click **Close**.

> *(Optional 401 demo: Call `GET /v1/orders` BEFORE authorizing or enter `wrong-key` -> returns `401 AUTHENTICATION_ERROR`.)*

---

### Step 4 — Create Orders (`POST /v1/orders`)

1. Expand **`POST /v1/orders`** -> click **Try it out**.

#### Case A — Success Input 1 (PREPAID Order -> creates `ORD-1001`)

Paste this JSON into Request Body and click **Execute**:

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

- **Expected Response (`201 Created` + header `Location: /v1/orders/ORD-1001`):**

```json
{
  "order_id": "ORD-1001",
  "status": "CREATED",
  "total": "999.00"
}
```

#### Case B — Success Input 2 (COD Order -> creates `ORD-1002`)

Paste this JSON (`cod_amount` equals `qty * unit_price = 1250.00`) and click **Execute**:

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

- **Expected Response (`201 Created` + header `Location: /v1/orders/ORD-1002`):**

```json
{
  "order_id": "ORD-1002",
  "status": "CREATED",
  "total": "1250.00"
}
```

#### Case C — Failed Input (`422 VALIDATION_ERROR`: bad phone, bad pincode, wrong `cod_amount`)

Paste this invalid JSON and click **Execute**:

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

- **Expected Error Output (`422 Unprocessable Entity`):**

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

---

### Step 5 — Fetch One Order (`GET /v1/orders/{order_id}`)

1. Expand **`GET /v1/orders/{order_id}`** -> click **Try it out**.

- **Success Input:** Enter `order_id` = **`ORD-1001`** -> click **Execute**.
- **Expected Response (`200 OK`):**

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

- **Failed Input (Order Missing):** Enter `order_id` = **`ORD-9999`** -> click **Execute**.
- **Expected Error Output (`404 Not Found`):**

```json
{
  "error": {
    "code": "ORDER_NOT_FOUND",
    "message": "Order ORD-9999 not found",
    "request_id": "req-997b8a26990b"
  }
}
```

---

### Step 6 — List & Paginate Orders (`GET /v1/orders`)

1. Expand **`GET /v1/orders`** -> click **Try it out**.

- **Success Input:** Set `status` = **`CREATED`**, `limit` = **`10`**, `offset` = **`0`** -> click **Execute**.
- **Expected Response (`200 OK` + response header `x-total-count: 2`):**

```json
[
  {
    "order_id": "ORD-1001",
    "status": "CREATED",
    "total": "999.00"
  },
  {
    "order_id": "ORD-1002",
    "status": "CREATED",
    "total": "1250.00"
  }
]
```

- **Failed Input (Invalid Query Bound):** Set `limit` = **`500`** (max is `100`) -> click **Execute**.
- **Expected Error Output (`422 Unprocessable Entity`):**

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

---

### Book Shipment With Courier (`POST /v1/orders/{order_id}/shipments`)

Make sure Terminal 2 (`swiftkart` on port `8001`) is running before executing this step.

1. Expand **`POST /v1/orders/{order_id}/shipments`** -> click **Try it out**.

- **Success Input (`201 Created`):**
  Enter `order_id` = **`ORD-1002`**, Request body:

```json
{
  "courier": "swiftkart"
}
```

- **Expected Response (`201 Created`):**

```json
{
  "order_id": "ORD-1002",
  "courier": "swiftkart",
  "awb": "SWIFTKART-ORD-1002",
  "status": "SHIPPED"
}
```

- **Failed Input 1 (`409 Conflict` — Already Shipped):** Click **Execute** again on `ORD-1002` -> returns `409` (`INVALID_ORDER_STATE`).
- **Failed Input 2 (`404 Not Found`):** Enter `order_id` = **`ORD-9999`** -> returns `404` (`ORDER_NOT_FOUND`).
- **Failed Input 3 (`502 Bad Gateway` — Courier Unavailable):** Stop Terminal 2 (`8001`) or set `COURIER_FAILURE_RATE=1.0`, then book a new `CREATED` order -> returns `502` (`COURIER_UPSTREAM_ERROR`).

---

### Step 7 — Concurrent Multi-Courier Tracking (`GET /v1/orders/{order_id}/tracking`)

**Before testing this endpoint**, confirm Terminals 2, 3, and 4 are running:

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

1. Expand **`GET /v1/orders/{order_id}/tracking`** -> click **Try it out**.

- **Success Input (All 3 Couriers Healthy):** Enter `order_id` = **`ORD-1001`** -> click **Execute**.
- **Expected Response (`200 OK`, header `x-partial-result: false`):**

```json
{
  "order_id": "ORD-1001",
  "results": [
    {
      "courier": "swiftkart",
      "status": "IN_TRANSIT",
      "last_update": "2026-12-18T02:44:47+00:00"
    },
    {
      "courier": "bluepost",
      "status": "IN_TRANSIT",
      "last_update": "2026-12-18T02:44:47+00:00"
    },
    {
      "courier": "dashline",
      "status": "IN_TRANSIT",
      "last_update": "2026-12-18T02:44:47+00:00"
    }
  ],
  "errors": [],
  "partial": false
}
```

- **Partial Failure Demo (`x-partial-result: true`):** Stop Terminal 4 (`Ctrl+C`) or restart DashLine with `$env:COURIER_DELAY_SECONDS="3.0"`, then click **Execute** again on `ORD-1001`:

```json
{
  "order_id": "ORD-1001",
  "results": [
    { "courier": "swiftkart", "status": "IN_TRANSIT", "last_update": "2026-12-18T02:44:47+00:00" },
    { "courier": "bluepost", "status": "IN_TRANSIT", "last_update": "2026-12-18T02:44:47+00:00" }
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

- **Failed Input (Order Missing):** Enter `order_id` = **`ORD-9999`** -> **`404 Not Found`** (`ORDER_NOT_FOUND`).

---

### Step 8 — Test Signed Webhook with HMAC (`POST /v1/webhooks/courier`)

> **Important:** HMAC-SHA256 verifies the **exact character-for-character raw bytes** of the JSON body (every space and newline counts). Never compute a hash from formatted JSON and send minified JSON (or vice versa). Follow these exact commands so it works 100% every time:

#### Sub-step 8.1 — Generate Exact HMAC Signature in Terminal 5 (PowerShell)

Copy-paste this entire block into **Terminal 5** (inside `order-tracking-api-ashish` — it reads your real `WEBHOOK_SECRET` from `.env` automatically and prints the two exact values to copy):

```powershell
$secretLine = Get-Content .env | Where-Object { $_ -like "WEBHOOK_SECRET=*" } | Select-Object -First 1
$secret = ($secretLine -split "=", 2)[1].Trim()
$body = '{"event_id":"evt-1001","awb":"ORD-1001","status":"IN_TRANSIT","occurred_at":"2026-12-16T10:45:00Z"}'
$bytes = [System.Text.Encoding]::UTF8.GetBytes($body)
$hmac = [System.Security.Cryptography.HMACSHA256]::new([System.Text.Encoding]::UTF8.GetBytes($secret))
$hash = ($hmac.ComputeHash($bytes) | ForEach-Object { $_.ToString("x2") }) -join ""
Write-Host "1) Copy into Swagger X-Signature:" "sha256=$hash"
Write-Host "2) Copy into Swagger Request Body:" $body
```

Terminal 5 prints (with default `.env`):

```text
1) Copy into Swagger X-Signature: sha256=c498175c33d5af1f5bab8a01e4b82f8b8f2c505ff15e919741839cb2b6012108
2) Copy into Swagger Request Body: {"event_id":"evt-1001","awb":"ORD-1001","status":"IN_TRANSIT","occurred_at":"2026-12-16T10:45:00Z"}
```

#### Sub-step 8.2 — Test Valid + Duplicate Webhook Inside Swagger UI

1. In Swagger UI, expand **`POST /v1/webhooks/courier`** -> click **Try it out**.
2. In **`X-Signature`**, paste line (1) printed by Terminal 5:
   `sha256=c498175c33d5af1f5bab8a01e4b82f8b8f2c505ff15e919741839cb2b6012108`
3. In **Request body**, select everything currently in the textarea (`Ctrl+A`), delete it, and paste exact 1-line JSON from line (2):
   `{"event_id":"evt-1001","awb":"ORD-1001","status":"IN_TRANSIT","occurred_at":"2026-12-16T10:45:00Z"}`
4. Click **Execute** -> **Expected Success Output (`202 Accepted`):**

```json
{
  "accepted": true
}
```

5. Click **Execute** a **second time** (same signature & body) -> **Expected Duplicate Output (`202 Accepted`):**

```json
{
  "accepted": true,
  "duplicate": true
}
```

6. Re-run **`GET /v1/orders/ORD-1001`** in Swagger UI -> verify `"status"` is now **`"IN_TRANSIT"`**!

#### Sub-step 8.3 — Test Webhook Failures (`401` and `422`)

- **Failed Input 1 (`401 Unauthorized` — Bad Signature):**
  Change **`X-Signature`** in Swagger UI to `sha256=wrong` -> click **Execute**:

```json
{
  "error": {
    "code": "AUTHENTICATION_ERROR",
    "message": "Invalid or missing webhook signature.",
    "request_id": "req-fe78b99f889a"
  }
}
```

- **Failed Input 2 (`422 Unprocessable Entity` — Valid Signature, Unsupported Status):**
  Run these lines in Terminal 5 to sign an invalid payload, then paste the two printed values into Swagger UI:

```powershell
$secretLine = Get-Content .env | Where-Object { $_ -like "WEBHOOK_SECRET=*" } | Select-Object -First 1
$secret = ($secretLine -split "=", 2)[1].Trim()
$badBody = '{"event_id":"","awb":"ORD-1001","status":"UNKNOWN_STATUS","occurred_at":""}'
$hmac = [System.Security.Cryptography.HMACSHA256]::new([System.Text.Encoding]::UTF8.GetBytes($secret))
$badHash = ($hmac.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($badBody)) | ForEach-Object { $_.ToString("x2") }) -join ""
Write-Host "1) Copy into Swagger X-Signature:" "sha256=$badHash"
Write-Host "2) Copy into Swagger Request Body:" $badBody
```

- **Expected Error Output (`422 Unprocessable Entity`):**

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

#### Sub-step 8.4 — One-Command Direct Terminal Webhook Test (Without Swagger Copy-Paste)

```powershell
$secret = ((Get-Content .env | Where-Object { $_ -like "WEBHOOK_SECRET=*" } | Select-Object -First 1) -split "=", 2)[1].Trim()
$body = '{"event_id":"evt-term-1","awb":"ORD-1001","status":"IN_TRANSIT","occurred_at":"2026-12-16T10:45:00Z"}'
$hmac = [System.Security.Cryptography.HMACSHA256]::new([System.Text.Encoding]::UTF8.GetBytes($secret))
$sig = "sha256=" + (($hmac.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($body)) | ForEach-Object { $_.ToString("x2") }) -join "")

# 1st call -> accepted: true | 2nd call -> accepted: true, duplicate: true
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/webhooks/courier" -Headers @{ "X-Signature" = $sig } -ContentType "application/json" -Body $body
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/v1/webhooks/courier" -Headers @{ "X-Signature" = $sig } -ContentType "application/json" -Body $body
```

---

### Step 9 — Cancel Order & State Guard (`DELETE /v1/orders/{order_id}`)

1. Expand **`DELETE /v1/orders/{order_id}`** -> click **Try it out**.

- **Failed Input 1 (Order Already `IN_TRANSIT` after Step 8 Webhook):**
  Enter `order_id` = **`ORD-1001`** -> click **Execute**.
- **Expected Error Output (`409 Conflict`):**

```json
{
  "error": {
    "code": "INVALID_ORDER_STATE",
    "message": "Cannot cancel an order with a shipment in transit.",
    "request_id": "req-9da39ff99646"
  }
}
```

- **Success Input (Eligible `CREATED` Order):**
  Enter `order_id` = **`ORD-1002`** -> click **Execute**.
- **Expected Output:** **`204 No Content`** (empty response body).

- **Failed Input 2 (Order Not Found):**
  Enter `order_id` = **`ORD-9999`** -> **`404 Not Found`** (`ORDER_NOT_FOUND`).

---

## 7. API-Key Authentication

Protected order routes require the `X-API-Key` header:

```http
X-API-Key: key-123
```

Allowed keys come from `API_KEYS` in `.env`. Missing or invalid keys return HTTP `401` (`AUTHENTICATION_ERROR`). `/v1/webhooks/courier` uses HMAC `X-Signature` instead of `X-API-Key`.

## 8. Asynchronous Courier Tracking (M6)

Implementation: `src/tracking_api/couriers.py`

1. Verifies the order exists via `OrderService`.
2. Reuses the single `httpx.AsyncClient` pool created inside FastAPI `lifespan`.
3. Dispatches concurrent `GET` calls to SwiftKart (`8001`), BluePost (`8002`), and DashLine (`8003`) using `asyncio.gather(*tasks, return_exceptions=True)` bounded by `asyncio.Semaphore(3)`.
4. Enforces `COURIER_TIMEOUT_SECONDS` (`2.0s`) per partner and returns partial healthy results (`X-Partial-Result: true`) whenever one partner fails or times out.

## 9. Signed Webhooks and HMAC Verification (M8)

Implementation: `src/tracking_api/webhooks.py` & `src/tracking_api/main.py`

1. Reads exact raw bytes via `await request.body()` before JSON parsing.
2. Computes expected `sha256=<hex>` using `WEBHOOK_SECRET`.
3. Validates `X-Signature` with constant-time `hmac.compare_digest()` (`401` on mismatch, BEFORE any `422` validation runs).
4. Parses `WebhookEvent` (`models.py`), reserves `event_id` for O(1) idempotency (`_processed_event_ids`), and schedules `process_webhook_event` in `BackgroundTasks`.

## 10. Fake Courier Servers (M7)

Implementation: `fake_couriers/app.py`

- Controlled via `COURIER_NAME`, `COURIER_DELAY_SECONDS`, and `COURIER_FAILURE_RATE` (`0.0`–`1.0`).
- Simulates non-blocking network latency via `await asyncio.sleep(...)` and transient faults via HTTP `503`.

## 11. Timing Evidence & Blocking Comparison (M6 & M7)

### M6 Sequential vs. Concurrent Fan-out (`COURIER_DELAY_SECONDS=0.6`)

| Pattern | Measured Total Duration (3 Couriers) | Outcome |
|---|---:|---|
| Sequential partner calls | `1.859s` | Sum of all three courier delays |
| Concurrent `asyncio.gather` (`CourierGateway`) | `0.629s`–`0.928s` | Bounded by slowest courier (~`0.6s`) |

### M7 Blocking Trap Benchmark (`tracking_api.blocking_demo`)

Measured locally with all 3 fake courier servers running (`COURIER_DELAY_SECONDS=0.6`, `COURIER_FAILURE_RATE=0.0`) under **20 concurrent tracking requests**, using Project 1's synchronous `FastShipClient` (`requests`) for the sync approaches:

```powershell
# Terminal A: .\.venv\Scripts\python.exe -m uvicorn tracking_api.blocking_demo:app --port 8011
# Terminal B: .\.venv\Scripts\python.exe -m tracking_api.blocking_demo
```

| Approach | `/health` p95 (ms) | Event Loop Behaviour |
|---|---:|---|
| A. Direct sync `FastShipClient` (`requests`) in `async def` | `10024.7` | Event loop blocked (hit 10s `/health` probe timeout) |
| B. Sync `FastShipClient` (`requests`) via `asyncio.to_thread()` | `26.2` | Offloaded to thread pool; `/health` stays responsive |
| C. Native async `httpx.AsyncClient` + `asyncio.gather()` | `123.7` | Non-blocking native async I/O (production choice) |

## 12. Request ID Middleware (M10)

Implementation: `src/tracking_api/middleware.py`

- Pure ASGI middleware wrapping `(scope, receive, send)` without buffering streams.
- Reads incoming `X-Request-ID` or generates `req-<12 hex>`.
- Stores the correlation ID in `contextvars.ContextVar`, mirrors it to response headers and `errors.py` error payloads, and resets the token in `finally`.

## 13. Request Logging

Configured via Python's `logging` module (`configure_request_logging()`):

```text
2026-12-18 08:23:52 INFO my-trace-1 GET /health 200 15ms
2026-12-18 08:23:53 INFO req-8d4c8cb9b2c4 POST /v1/orders 201 26ms
2026-12-18 08:23:53 INFO req-04b4be65229e DELETE /v1/orders/ORD-1001 409 9ms
```

Sensitive secrets (`API_KEYS`, `WEBHOOK_SECRET`, `X-API-Key`, `X-Signature`) are never written to logs.

## 14. Processing-Time Header (M10)

Every HTTP response emits `X-Process-Time-ms` measured using monotonic `time.perf_counter()` in milliseconds.

## 15. Health vs. Readiness

| Endpoint | Purpose | Status Codes |
|---|---|---|
| `/health` | Process liveness probe | `200` |
| `/ready` | Dependency readiness (`http_client` active + repository OK) | `200` / `503` |

## 16. Docker Deployment

```powershell
docker build -t order-tracking-api-ashish .
docker run -p 8000:8000 --env-file .env order-tracking-api-ashish
```

- Runs under non-root user `appuser` (`UID 10001`).
- Excludes `.env` and caches via `.dockerignore`.
- Inside Docker, update `COURIER_URLS` if targeting courier services running outside the container (`localhost` refers to the container itself).

## 17. Manual Terminal Verification for M10 (Request IDs, P95 Latency & Smoke-Checks)

Run these commands in a PowerShell terminal while the API server is running on `http://127.0.0.1:8000` (use `-UseBasicParsing` with `Invoke-WebRequest` to skip Windows PowerShell's HTML security prompt).

### 17.1 Test `X-Request-ID` & `X-Process-Time-ms` Headers (PowerShell)

```powershell
# 1) Custom X-Request-ID -> server echoes the same x-request-id and adds x-process-time-ms
Invoke-WebRequest -UseBasicParsing `
  -Uri "http://127.0.0.1:8000/health" `
  -Headers @{"X-Request-ID"="test-123"}

# 2) No X-Request-ID -> server auto-generates req-<12 hex> and reports x-process-time-ms
$response = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8000/health"
$response.Headers
```

### 17.2 Test Protected Route & Error Correlation ID (`X-Request-ID`)

```powershell
# Protected route with custom request ID
Invoke-WebRequest -UseBasicParsing `
  -Uri "http://127.0.0.1:8000/v1/orders" `
  -Headers @{"X-API-Key"="key-123"; "X-Request-ID"="demo-req-1"}

# Error response (404) still echoes X-Request-ID in both headers and JSON error.request_id
curl.exe -i -H "X-API-Key: key-123" -H "X-Request-ID: err-trace-1" http://127.0.0.1:8000/v1/orders/ORD-9999
```

### 17.3 Manual 95th Percentile (P95) Speed Check in Terminal

Run 50 sequential requests and compute **Min / Avg / P50 / P95 / Max** latency (ms) directly in PowerShell:

```powershell
# P95 latency check on GET /health (50 requests)
$times = 1..50 | ForEach-Object {
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $null = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8000/health"
    $sw.Stop()
    [math]::Round($sw.Elapsed.TotalMilliseconds, 2)
}
$sorted = $times | Sort-Object
$p50 = $sorted[[int]([math]::Ceiling(0.50 * $sorted.Count) - 1)]
$p95 = $sorted[[int]([math]::Ceiling(0.95 * $sorted.Count) - 1)]
$avg = [math]::Round(($sorted | Measure-Object -Average).Average, 2)
Write-Host "GET /health ($($sorted.Count) reqs) -> Min: $($sorted[0]) ms | Avg: $avg ms | P50: $p50 ms | P95: $p95 ms | Max: $($sorted[-1]) ms"
```

```powershell
# P95 latency check on protected GET /v1/orders (50 requests)
$times = 1..50 | ForEach-Object {
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $null = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8000/v1/orders" -Headers @{"X-API-Key"="key-123"}
    $sw.Stop()
    [math]::Round($sw.Elapsed.TotalMilliseconds, 2)
}
$sorted = $times | Sort-Object
$p95 = $sorted[[int]([math]::Ceiling(0.95 * $sorted.Count) - 1)]
Write-Host "GET /v1/orders ($($sorted.Count) reqs) -> P95 Latency: $p95 ms"
```

> Tip: Check your Uvicorn server terminal while running these commands to see the matching structured logs (`timestamp LEVEL request_id METHOD PATH STATUS duration_ms`).

### 17.4 Quick `curl.exe` Smoke-Checks

```powershell
curl.exe -i http://127.0.0.1:8000/health
curl.exe -i http://127.0.0.1:8000/ready
curl.exe -i -H "X-API-Key: key-123" -H "X-Request-ID: demo-req-1" http://127.0.0.1:8000/v1/orders
```

## 18. Code Quality Checks

```powershell
.\.venv\Scripts\black.exe --check .
.\.venv\Scripts\ruff.exe check .
.\.venv\Scripts\mypy.exe src
git diff --check
```

## 19. Known Limitations

- `InMemoryOrderRepository` resets orders and `_processed_event_ids` when the server restarts.
- Single-process `BackgroundTasks` runs inside the worker process rather than a durable external broker.
- `M9` pytest unit suite was skipped per milestone configuration (`M1–M8 + M10`).

## 20. Project Summary

The Unified Order Tracking API delivers validated REST order management, concurrent `asyncio.gather` tracking fan-out with partial-failure resilience, raw-body HMAC webhook security with idempotency, ASGI `ContextVar` request tracing, structured logging, timing benchmarks, and non-root Docker packaging.
