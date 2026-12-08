
import os
import psycopg

from typing import Literal
from fastapi import FastAPI, HTTPException, Response, Query
from pydantic import BaseModel, Field, ConfigDict
from prometheus_client import (
    Counter,
    Histogram,
    generate_latest,
    CONTENT_TYPE_LATEST
)
from time import perf_counter

from db import connect


app = FastAPI(
    title="PhoenixOps API",
    description="Incident Management Platform",
    version="1.0.0"
)


REQUESTS = Counter(
    "phoenix_http_requests_total",
    "Total HTTP requests",
    ["status"]
)

LATENCY = Histogram(
    "phoenix_http_request_duration_seconds",
    "HTTP request duration"
)


class TicketIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=120)
    status: Literal["open", "closed"] = "open"


class TicketUpdate(BaseModel):
    status: Literal["open", "closed"]


@app.middleware("http")
async def record_requests(request, call_next):
    start = perf_counter()
    response = await call_next(request)

    if request.url.path != "/metrics":
        REQUESTS.labels(str(response.status_code)).inc()
        LATENCY.observe(perf_counter() - start)

    return response


@app.get("/")
def root():
    return {
        "application": "PhoenixOps",
        "status": "online"
    }


@app.get("/healthz")
def health():
    return {"status": "ok"}


@app.get("/readyz")
def readiness():
    try:
        with connect() as conn:
            conn.execute("SELECT 1 FROM tickets LIMIT 1")

    except (psycopg.Error, KeyError):
        raise HTTPException(
            status_code=503,
            detail="Database unavailable"
        )

    return {"status": "ready"}


@app.get("/api/version")
def version():
    return {
        "version": os.getenv("APP_VERSION", "dev")
    }


@app.get("/metrics")
def metrics():
    return Response(
        content=generate_latest(),
        media_type=CONTENT_TYPE_LATEST
    )


@app.get("/api/tickets")
def list_tickets(
    status: Literal["open", "closed"] | None = None,
    limit: int = Query(default=100, ge=1, le=500)
):
    try:
        with connect() as conn:
            if status is None:
                rows = conn.execute(
                    """
                    SELECT * FROM tickets
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s
                    """,
                    (limit,)
                ).fetchall()

            else:
                rows = conn.execute(
                    """
                    SELECT * FROM tickets
                    WHERE status = %s
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s
                    """,
                    (status, limit)
                ).fetchall()

            return rows

    except (psycopg.Error, KeyError):
        raise HTTPException(503, "Database unavailable")


@app.get("/api/tickets/{ticket_id}")
def get_ticket(ticket_id: int):
    try:
        with connect() as conn:
            ticket = conn.execute(
                "SELECT * FROM tickets WHERE id = %s",
                (ticket_id,)
            ).fetchone()

            if ticket is None:
                raise HTTPException(404, "Ticket not found")

            return ticket

    except (psycopg.Error, KeyError):
        raise HTTPException(503, "Database unavailable")


@app.post("/api/tickets", status_code=201)
def create_ticket(data: TicketIn):
    try:
        with connect() as conn:
            ticket = conn.execute(
                """
                INSERT INTO tickets (title, status)
                VALUES (%s, %s)
                RETURNING *
                """,
                (data.title, data.status)
            ).fetchone()

            return ticket

    except (psycopg.Error, KeyError):
        raise HTTPException(503, "Database unavailable")


@app.patch("/api/tickets/{ticket_id}")
def update_ticket(ticket_id: int, data: TicketUpdate):
    try:
        with connect() as conn:
            ticket = conn.execute(
                """
                UPDATE tickets
                SET status = %s
                WHERE id = %s
                RETURNING *
                """,
                (data.status, ticket_id)
            ).fetchone()

            if ticket is None:
                raise HTTPException(404, "Ticket not found")

            return ticket

    except (psycopg.Error, KeyError):
        raise HTTPException(503, "Database unavailable")


@app.get("/api/stats")
def statistics():
    try:
        with connect() as conn:
            return conn.execute(
                """
                SELECT
                    COUNT(*) AS total,
                    COUNT(*) FILTER (
                        WHERE status = 'open'
                    ) AS opened,
                    COUNT(*) FILTER (
                        WHERE status = 'closed'
                    ) AS closed
                FROM tickets
                """
            ).fetchone()

    except (psycopg.Error, KeyError):
        raise HTTPException(503, "Database unavailable")
