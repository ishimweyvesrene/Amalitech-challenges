# Idempotency Gateway API

A Python FastAPI-based payment processing system that guarantees idempotent request handling. This gateway ensures that duplicate requests with the same idempotency key return cached responses, preventing duplicate charges while handling race conditions gracefully.

## Table of Contents

- [Overview](#overview)
- [Tech Stack](#tech-stack)
- [Project Structure](#project-structure)
- [Architecture](#architecture)
- [Setup Instructions](#setup-instructions)
- [API Documentation](#api-documentation)
- [Request Flow Sequence](#request-flow-sequence)
- [Design Decisions](#design-decisions)
- [Developers Choice - Key Expiry (TTL)](#developers-choice---key-expiry-ttl)
- [Testing the API](#testing-the-api)

---

## Overview

This Idempotency Gateway prevents duplicate payment processing by:

1. **Tracking requests** using unique Idempotency Keys
2. **Caching responses** to return immediately for duplicate requests
3. **Handling race conditions** by tracking in-flight requests
4. **Detecting conflicts** when the same key is used with different payloads
5. **Expiring old keys** after 24 hours to free up memory

## Tech Stack

- **Framework**: FastAPI (modern, fast, and async-first)
- **ASGI Server**: Uvicorn
- **Language**: Python 3.8+
- **Storage**: In-memory Python dictionary (no external dependencies)
- **Concurrency**: Python asyncio + threading locks

## Project Structure

```
idempotency-gateway/
├── main.py              # FastAPI application with all endpoints
├── requirements.txt     # Python dependencies
└── README.md           # This file
```

## Architecture

### In-Memory Store Structure

```python
store = {
  "<idempotency-key>": {
    "request_body": { "amount": 100, "currency": "GHS" },
    "response_body": { "status": "Charged 100 GHS", "transaction_id": "uuid" },
    "status_code": 201,
    "created_at": 1234567890.123  # Unix timestamp
  }
}

in_flight = {"key-currently-being-processed", ...}
```

### Thread-Safety

The application uses `threading.Lock` for thread-safe access to:

- `store_lock`: Protects concurrent access to the main store
- `in_flight_lock`: Protects the in-flight request tracking set

---

## Setup Instructions

### 1. Install Dependencies

```bash
# Create a virtual environment (recommended)
python -m venv venv

# Activate the virtual environment
# On Windows:
venv\Scripts\activate
# On macOS/Linux:
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Run the Server

```bash
# Start the API server
uvicorn main:app --reload --host 0.0.0.0 --port 8001
```

The server will start at: **http://localhost:8001**

### 3. Verify the Server is Running

```bash
curl http://localhost:8001/health
```

Expected response:

```json
{ "status": "healthy" }
```

---

## API Documentation

### POST /process-payment

Process a payment with idempotency guarantee.

#### Request Headers

| Header            | Type   | Required | Description                                               |
| ----------------- | ------ | -------- | --------------------------------------------------------- |
| `Idempotency-Key` | string | ✅ Yes   | Unique identifier for the request (UUID or custom string) |
| `Content-Type`    | string | ✅ Yes   | Must be `application/json`                                |

#### Request Body

```json
{
  "amount": 100,
  "currency": "GHS"
}
```

#### Response Headers

| Header        | Values | Description                                   |
| ------------- | ------ | --------------------------------------------- |
| `X-Cache-Hit` | `true` | Present only when returning a cached response |

#### Response Status Codes

| Status            | Meaning                              |
| ----------------- | ------------------------------------ |
| `201 Created`     | New payment processed successfully   |
| `400 Bad Request` | Missing `Idempotency-Key` header     |
| `409 Conflict`    | Key used with different request body |

---

## Request Flow Sequence

The following Mermaid diagram shows the complete request flow with all decision points:

```mermaid
sequenceDiagram
    actor Client
    participant Gateway as Idempotency<br/>Gateway
    participant Store as In-Memory<br/>Store
    participant Processing as Payment<br/>Processing

    Note over Gateway: Check 1: Missing Key
    Client->>Gateway: POST /process-payment<br/>(without Idempotency-Key)
    Gateway-->>Client: 400 Bad Request<br/>Error: "Idempotency-Key header is required"

    Note over Gateway: Check 2: In-Flight Request
    Client->>Gateway: POST /process-payment<br/>(Idempotency-Key = "key-001")
    Gateway->>Store: Check if key is in_flight
    Store-->>Gateway: Yes, in_flight
    Gateway->>Gateway: Poll every 200ms<br/>(up to 10 seconds)
    Gateway->>Store: Wait for processing to complete
    Store-->>Gateway: Processing done
    Gateway->>Store: Retrieve cached response
    Store-->>Gateway: Return stored response
    Gateway-->>Client: 200/201 with cached data<br/>Header: X-Cache-Hit: true

    Note over Gateway: Check 3: Duplicate (Same Body)
    Client->>Gateway: POST /process-payment<br/>Idempotency-Key: "key-001"<br/>Body: {amount: 100, currency: "GHS"}
    Gateway->>Store: Check if key exists
    Store-->>Gateway: Yes, found
    Gateway->>Gateway: Compare request body<br/>with stored body
    alt Bodies Match
        Gateway-->>Client: Return cached response<br/>Status: 201<br/>Header: X-Cache-Hit: true
    end

    Note over Gateway: Check 4: Duplicate (Different Body)
    Client->>Gateway: POST /process-payment<br/>Idempotency-Key: "key-001"<br/>Body: {amount: 500, currency: "GHS"}
    Gateway->>Store: Check if key exists
    Store-->>Gateway: Yes, found
    Gateway->>Gateway: Compare request body<br/>with stored body
    alt Bodies Don't Match
        Gateway-->>Client: 409 Conflict<br/>Error: "Idempotency key already used<br/>for a different request body."
    end

    Note over Gateway: Check 5: New Request (Happy Path)
    Client->>Gateway: POST /process-payment<br/>Idempotency-Key: "key-002"<br/>Body: {amount: 100, currency: "GHS"}
    Gateway->>Store: Check if key exists
    Store-->>Gateway: Not found
    Gateway->>Store: Mark key as in_flight
    Gateway->>Processing: Begin processing<br/>asyncio.sleep(2 seconds)
    Processing-->>Gateway: Processing complete
    Gateway->>Store: Generate transaction_id<br/>Save response with timestamp
    Gateway->>Store: Remove key from in_flight
    Gateway-->>Client: 201 Created<br/>Body: {status: "Charged 100 GHS", transaction_id: "uuid"}<br/>(No X-Cache-Hit header)
```

---

## Design Decisions

### 1. Why FastAPI?

**Advantages:**

- **Modern & async-first**: Built on top of Starlette and Pydantic, designed for high-performance async applications
- **Automatic documentation**: Provides interactive Swagger UI and ReDoc documentation out of the box
- **Type hints**: Built-in request/response validation using Pydantic models
- **Fast**: Comparable performance to Go and Node.js frameworks
- **Easy to learn**: Intuitive decorator-based routing similar to Flask but more powerful

**Alternative considerations:**

- Django REST Framework: Too heavy for a microservice; designed for full-stack applications
- Flask: Lacks native async support; requires manual validation with additional libraries

### 2. Why In-Memory Dictionary Instead of Redis?

**Advantages of in-memory dict:**

- **No external dependencies**: Simpler deployment; no Redis server to manage
- **Perfect for demo/testing**: Ideal for understanding the idempotency pattern without infrastructure overhead
- **Development speed**: Instant start-up; no network overhead

**Trade-offs:**

- **Not persistent**: Data is lost on server restart (acceptable for this gateway design)
- **Single-process only**: Cannot be shared across multiple server instances
- **Limited scalability**: Memory grows unbounded without the TTL cleanup task

**Why not Redis?**

- Would add operational complexity for a gateway microservice
- Requires Redis infrastructure setup
- For this proof-of-concept, in-memory is ideal

**Real-world consideration:**
In production, Redis or a distributed cache would be used, and the TTL cleanup would be handled by Redis's native key expiration feature.

### 3. Why asyncio.sleep(2) for Processing Simulation?

**Design choice:**

- Demonstrates async-first architecture
- Allows the server to handle other requests while processing is simulated
- More realistic than a synchronous sleep (which would block the entire thread)
- Shows the actual I/O-bound nature of payment processing (network calls to payment processors)

**Alternative considerations:**

- `time.sleep(2)`: Would block the entire server thread; not production-like
- Actual external API call: Would require mocking for testing; more complex

### 4. Thread-Safety with Locks

The application uses `threading.Lock` because:

- FastAPI runs multiple worker threads (via Uvicorn)
- Shared dictionaries can face race conditions without synchronization
- Locks ensure atomic operations on `store` and `in_flight`

---

## Developer's Choice - Key Expiry (TTL)

### Why Key Expiry Matters in Production

**The Problem:**
Without expiration, idempotency keys accumulate indefinitely, consuming more memory over time.

**The Solution:**
Every stored key includes a `created_at` timestamp. A background task runs every 60 seconds and removes keys older than 24 hours.

```python
async def cleanup_expired_keys():
    while True:
        await asyncio.sleep(60)

        current_time = time.time()
        for key, data in list(store.items()):
            created_at = data.get("created_at", 0)
            age_seconds = current_time - created_at

            if age_seconds > 86400:  # 24 hours in seconds
                del store[key]
```

### Real-World Fintech Behavior

Most payment processors implement similar TTL strategies:

- **Stripe**: Idempotency keys expire after 24 hours
- **Square**: Supports custom expiration windows
- **PayPal**: Keys expire after 45 minutes

### Benefits

1. **Memory efficiency**: Old keys don't consume memory indefinitely
2. **Security**: Stale keys cannot be replayed after 24 hours
3. **Production-ready**: Mimics real-world payment gateway behavior
4. **Configurable**: The 24-hour window can be adjusted based on business requirements

### Monitoring

The `/store-stats` endpoint provides visibility into key expiration:

```bash
curl http://localhost:8001/store-stats
```

Response:

```json
{
  "store_size": 42,
  "in_flight_count": 2,
  "keys": ["key-001", "key-002", ...]
}
```

---

## Testing the API

### Test 1: Happy Path (New Payment)

```bash
curl -X POST http://localhost:8001/process-payment \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: key-001" \
  -d '{"amount": 100, "currency": "GHS"}'
```

**Expected Response (201 Created):**

```json
{
  "status": "Charged 100 GHS",
  "transaction_id": "a1b2c3d4-e5f6-47a8-9b0c-1d2e3f4a5b6c"
}
```

### Test 2: Duplicate Request (Same Body - Cache Hit)

```bash
curl -X POST http://localhost:8001/process-payment \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: key-001" \
  -d '{"amount": 100, "currency": "GHS"}'
```

**Expected Response (201 with X-Cache-Hit header):**

```
HTTP/1.1 201 Created
X-Cache-Hit: true

{
  "status": "Charged 100 GHS",
  "transaction_id": "a1b2c3d4-e5f6-47a8-9b0c-1d2e3f4a5b6c"
}
```

Notice the **same transaction_id** as Test 1 — the request was cached!

### Test 3: Conflict (Different Body)

```bash
curl -X POST http://localhost:8001/process-payment \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: key-001" \
  -d '{"amount": 500, "currency": "GHS"}'
```

**Expected Response (409 Conflict):**

```json
{
  "detail": "Idempotency key already used for a different request body."
}
```

### Test 4: Missing Idempotency-Key Header

```bash
curl -X POST http://localhost:8001/process-payment \
  -H "Content-Type: application/json" \
  -d '{"amount": 100, "currency": "GHS"}'
```

**Expected Response (400 Bad Request):**

```json
{
  "detail": "Idempotency-Key header is required"
}
```

### Test 5: Race Condition (In-Flight Request)

Open two terminals and run these commands **simultaneously**:

**Terminal 1:**

```bash
time curl -X POST http://localhost:8001/process-payment \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: key-race-1" \
  -d '{"amount": 100, "currency": "GHS"}'
```

**Terminal 2 (within 2 seconds of Terminal 1):**

```bash
time curl -X POST http://localhost:8001/process-payment \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: key-race-1" \
  -d '{"amount": 100, "currency": "GHS"}'
```

**Expected Behavior:**

- Both requests will return the **same transaction_id**
- Terminal 2 will wait for Terminal 1's processing to complete (with polling)
- Both will receive the cached response with `X-Cache-Hit: true`

---

## Debugging & Monitoring

### View Store Statistics

```bash
curl http://localhost:8001/store-stats | python -m json.tool
```

### Check Server Health

```bash
curl http://localhost:8001/health
```

### Enable Verbose Logging

Run the server with debug output:

```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8001 --log-level debug
```

---

## Summary

This Idempotency Gateway implements production-grade idempotency handling for payment systems:

✅ Prevents duplicate charges  
✅ Handles race conditions  
✅ Detects request body conflicts  
✅ Cleans up expired keys automatically  
✅ Thread-safe implementation  
✅ Async-first architecture  
✅ No external dependencies

Perfect for learning idempotent API design patterns and payment system architecture!
