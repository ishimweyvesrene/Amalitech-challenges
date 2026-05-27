

"""
Idempotency Gateway API for Payment Processing System


This module implements a REST API that ensures idempotent payment processing
using an in-memory store with TTL-based key expiry.
"""

from fastapi import FastAPI, Header, HTTPException, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel
import asyncio
import time
import uuid
from typing import Optional, Dict, Any
from datetime import datetime


# Data Models


class PaymentRequest(BaseModel):
    """Payment request schema."""
    amount: float
    currency: str


class PaymentResponse(BaseModel):
    """Payment response schema."""
    status: str
    transaction_id: str




store: Dict[str, Dict[str, Any]] = {}  # Main store for idempotency keys and responses
in_flight: set = set()  # Keys currently being processed

# TTL for idempotency keys (24 hours)
TTL_SECONDS = 24 * 60 * 60



# Background Tasks


async def cleanup_expired_keys():
    """Background task that removes keys older than 24 hours every 60 seconds."""
    while True:
        await asyncio.sleep(60)
        
        current_time = time.time()
        expired_keys = []
        
        for key, data in list(store.items()):
            created_at = data.get("created_at", 0)
            age_seconds = current_time - created_at
            
            if age_seconds > TTL_SECONDS:
                expired_keys.append(key)
        
        for key in expired_keys:
            del store[key]
        
        if expired_keys:
            print(f"[TTL Cleanup] Removed {len(expired_keys)} expired keys at {datetime.now()}")



# FastAPI Application


app = FastAPI(
    title="Idempotency Gateway",
    description="REST API for idempotent payment processing with idempotency key support",
    version="1.0.0"
)



# Request Handlers


@app.post(
    "/process-payment",
    status_code=201,
    response_model=PaymentResponse,
    summary="Process a payment with idempotency guarantee"
)
async def process_payment(
    payment: PaymentRequest,
    idempotency_key: Optional[str] = Header(None)
):
    """
    Process a payment request with idempotency guarantees.
    
    ## Request Headers
    - **Idempotency-Key** (required): Unique identifier for the payment request
    
    ## Request Body
    - **amount**: Payment amount (float)
    - **currency**: Currency code (e.g., "GHS")
    
    ## Behavior
    1. Missing Key: Returns 400 if Idempotency-Key header is missing
    2. In-Flight**: Polls for up to 10 seconds if the key is being processed
    3. Duplicate (Same Body): Returns cached response with X-Cache-Hit: true
    4. Duplicate (Different Body): Returns 409 Conflict
    5. New Request: Processes and saves response with transaction ID
    
    ## Response Headers
    - X-Cache-Hit: true if response is from cache, not included otherwise
    """
    
   
    # CHECK 1: Missing Idempotency-Key Header
    
    
    if not idempotency_key:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Idempotency-Key header is required"
        )
    
    # Convert request body to dict for comparison
    request_body_dict = payment.dict()
    
    
    # CHECK 2: In-Flight (Race Condition Guard)
    
    
    # Poll for up to 10 seconds (every 200ms) if key is in-flight
    start_time = time.time()
    poll_interval = 0.2  # 200ms
    timeout = 10  # 10 seconds
    
    while True:
        if idempotency_key not in in_flight:
            break
        
        if time.time() - start_time > timeout:
            break
        
        await asyncio.sleep(poll_interval)
    
    # After polling, check if key exists in store
    if idempotency_key in store:
        stored_data = store[idempotency_key]
        stored_body = stored_data["request_body"]
        
        
        # CHECK 3: Duplicate with Same Body (Idempotency)
        
        if stored_body == request_body_dict:
            response_body = stored_data["response_body"]
            response = JSONResponse(
                content=response_body,
                status_code=stored_data["status_code"],
                headers={"X-Cache-Hit": "true"}
            )
            return response
        
        
        # CHECK 4: Duplicate with Different Body (Conflict)
       
        
        else:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Idempotency key already used for a different request body."
            )
    
    
    # CHECK 5: New Request (Happy Path)
    
    # Mark key as in-flight
    in_flight.add(idempotency_key)
    
    try:
        # Simulate processing with 2-second delay
        await asyncio.sleep(2)
        
        # Generate transaction ID
        transaction_id = str(uuid.uuid4())
        
        response_body = {
            "status": f"Charged {payment.amount} {payment.currency}",
            "transaction_id": transaction_id
        }
        
        # Save to store with timestamp
        store[idempotency_key] = {
            "request_body": request_body_dict,
            "response_body": response_body,
            "status_code": 201,
            "created_at": time.time()
        }
        
        return PaymentResponse(**response_body)
    
    finally:
        # Remove from in-flight
        in_flight.discard(idempotency_key)


@app.get("/health", summary="Health check endpoint")
async def health_check():
    """
    Health check endpoint.
    
    Returns:
    - status: "healthy" if the service is running
    """
    return {"status": "healthy"}


@app.get("/store-stats", summary="View store statistics")
async def store_stats():
    """
    View current store statistics for debugging and monitoring.
    
    Returns:
    - store_size: Number of stored idempotency keys
    - in_flight_count: Number of keys currently being processed
    - keys: List of all stored idempotency keys
    """
    return {
        "store_size": len(store),
        "in_flight_count": len(in_flight),
        "keys": list(store.keys()),
        "timestamp": time.time()
    }


# Startup Events


@app.on_event("startup")
async def startup_event():
    """Start background cleanup task on application startup."""
    asyncio.create_task(cleanup_expired_keys())
    print("\n" + "=" * 70)
    print("  🚀 Idempotency Gateway API Server")
    print("=" * 70)
    print(f"  ✓ Server running on http://localhost:8001")
    print(f"  ✓ POST /process-payment - Process payment with idempotency")
    print(f"  ✓ GET /health - Health check")
    print(f"  ✓ GET /store-stats - View store statistics")
    print(f"  ✓ Docs available at http://localhost:8001/docs")
    print("=" * 70 + "\n")


@app.on_event("shutdown")
async def shutdown_event():
    """Cleanup on shutdown."""
    print("\n[INFO] Server shutting down...")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001, reload=True)
