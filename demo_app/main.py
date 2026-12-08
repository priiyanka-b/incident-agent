import asyncio
import json
import logging
import os
import random
import time

from fastapi import FastAPI , Request , Response
from fastapi.responses import JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST,Counter,Histogram,generate_latest
from pydantic import BaseModel , Field

SERVICE="checkout"

VERSION=os.getenv("APP_VERSION","v2.13.2")

class JsonFormatter(logging.Formatter):
    def format(self, record:logging.LogRecord)->str:
        entry={
            "time":self.formatTime(record),
            "level": record.levelname,
            "service": SERVICE,
            "version": VERSION,
            "message": record.getMessage(),
        }
        entry.update(getattr(record,"fields",{}))
        return json.dumps(entry)


handler=logging.StreamHandler()
handler.setFormatter(JsonFormatter())

logger=logging.getLogger("checkout")
logger.setLevel(logging.INFO)
logger.addHandler(handler)
logger.propagate=False

REQUESTS=Counter(
    "http_requests_total",
    "Total HTTP REQUESTS",
    ["service","endpoint","status"],

)

LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["service", "endpoint"],
)


class FaultConfig(BaseModel):
    error_rate: float = Field(0.0, ge=0.0, le=1.0)
    error_message: str = "upstream payment gateway timeout"
    latency_ms: int = Field(0, ge=0)


fault=FaultConfig()

app=FastAPI(title="Checkout Service APP")

@app.middleware("http")
async def record_metrics(request : Request , call_next):
    if request.url.path=="/metrics":
        return await call_next(request)

    start=time.perf_counter()
    response=await call_next(request)
    elapsed=time.perf_counter()-start

    endpoint=request.url.path
    REQUESTS.labels(SERVICE, endpoint, str(response.status_code)).inc()
    LATENCY.labels(SERVICE, endpoint).observe(elapsed)
    return response


@app.get("/checkout")

async def checkout():
    if fault.latency_ms:
        await asyncio.sleep(fault.latency_ms / 1000)

    if random.random() < fault.error_rate:
        logger.error(
            fault.error_message,
            extra={"fields":{"endpoint": "/checkout", "status": 500}}

        )
        return JSONResponse(status_code=500,content={"status": "error"})


    logger.info("checkout completed",extra={"fields": {"endpoint": "/checkout", "status": 200}})
    return {"status":"ok"}

@app.get("/admin/fault")
async def get_fault():
    return fault


@app.post("/admin/fault")
async def set_fault(new_fault: FaultConfig):
    global fault
    fault = new_fault
    logger.warning("fault configuration changed", extra={"fields": 
    new_fault.model_dump()})
    return fault


@app.get("/health")
async def health():
    return {"status": "healthy", "version": VERSION}


@app.get("/metrics")
async def metrics():
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)