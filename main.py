import time
import uuid
from collections import deque, defaultdict
from typing import Optional

from fastapi import FastAPI, Request, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ------------------------------------------------------------
# Your assigned values
# ------------------------------------------------------------
TOTAL_ORDERS = 57
RATE_LIMIT = 17          # requests
RATE_WINDOW_SECONDS = 10

# ------------------------------------------------------------
# Fixed catalog of orders 1..T for pagination
# ------------------------------------------------------------
CATALOG = [
    {"id": i, "item": f"item-{i}", "price": round(9.99 + i, 2)}
    for i in range(1, TOTAL_ORDERS + 1)
]

# ------------------------------------------------------------
# Idempotency store: idempotency_key -> created order
# ------------------------------------------------------------
IDEMPOTENCY_STORE = {}
NEXT_ORDER_ID = TOTAL_ORDERS + 1

# ------------------------------------------------------------
# Rate limiting: client_id -> deque of request timestamps
# ------------------------------------------------------------
CLIENT_REQUESTS = defaultdict(deque)


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        client_id = request.headers.get("X-Client-Id", "anonymous")
        now = time.time()
        bucket = CLIENT_REQUESTS[client_id]

        # Drop timestamps outside the sliding window
        while bucket and now - bucket[0] > RATE_WINDOW_SECONDS:
            bucket.popleft()

        if len(bucket) >= RATE_LIMIT:
            retry_after = max(1, int(RATE_WINDOW_SECONDS - (now - bucket[0])))
            return JSONResponse(
                status_code=429,
                content={"detail": "Rate limit exceeded"},
                headers={"Retry-After": str(retry_after)},
            )

        bucket.append(now)
        return await call_next(request)


app.add_middleware(RateLimitMiddleware)


@app.post("/orders", status_code=201)
async def create_order(request: Request, idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key")):
    if not idempotency_key:
        raise HTTPException(status_code=400, detail="Idempotency-Key header is required")

    if idempotency_key in IDEMPOTENCY_STORE:
        existing = IDEMPOTENCY_STORE[idempotency_key]
        return JSONResponse(status_code=200, content=existing)

    global NEXT_ORDER_ID
    order_id = NEXT_ORDER_ID
    NEXT_ORDER_ID += 1

    body = {}
    try:
        body = await request.json()
    except Exception:
        body = {}

    order = {"id": order_id, **(body if isinstance(body, dict) else {})}
    IDEMPOTENCY_STORE[idempotency_key] = order

    return JSONResponse(status_code=201, content=order)


@app.get("/orders")
def list_orders(limit: int = 10, cursor: Optional[str] = None):
    start_index = 0
    if cursor:
        try:
            start_index = int(cursor)
        except ValueError:
            start_index = 0

    end_index = min(start_index + limit, len(CATALOG))
    items = CATALOG[start_index:end_index]

    next_cursor = str(end_index) if end_index < len(CATALOG) else None

    return {"items": items, "next_cursor": next_cursor}
