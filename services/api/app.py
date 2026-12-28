import json
import logging
import os
import socket
import sys
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Literal, Optional
from urllib.parse import urlparse

import psycopg
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)
from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Structured JSON Logging (ingested by Promtail -> Loki)
# ---------------------------------------------------------------------------
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "service": "taskpulse-api",
            "pod": os.getenv("HOSTNAME", socket.gethostname()),
            "message": record.getMessage(),
        }
        for key in ("method", "path", "status", "duration_ms", "error", "client_ip"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload)


def configure_logging() -> logging.Logger:
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    logging.getLogger("uvicorn.access").disabled = True
    return logging.getLogger("taskpulse.api")


logger = configure_logging()

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
APP_VERSION = os.getenv("APP_VERSION", "1.0.0")
APP_ENV = os.getenv("APP_ENV", "production")
DB_CONNECT_TIMEOUT = int(os.getenv("DB_CONNECT_TIMEOUT", "3"))
DB_INIT_MAX_RETRIES = int(os.getenv("DB_INIT_MAX_RETRIES", "10"))
DB_INIT_RETRY_DELAY = float(os.getenv("DB_INIT_RETRY_DELAY", "2"))
SKIP_DB_INIT = os.getenv("SKIP_DB_INIT", "false").lower() == "true"


def build_database_url() -> str:
    explicit = os.getenv("DATABASE_URL", "").strip()
    if explicit:
        parsed = urlparse(explicit)
        if parsed.scheme not in ("postgres", "postgresql") or not parsed.hostname:
            raise ValueError(
                f"Invalid DATABASE_URL scheme or host: '{explicit}' "
                "(expected postgresql://user:pass@host:port/db)"
            )
        return explicit

    host = os.getenv("DB_HOST", "").strip()
    port = os.getenv("DB_PORT", "5432").strip()
    name = os.getenv("DB_NAME", "").strip()
    user = os.getenv("DB_USER", "").strip()
    password = os.getenv("DB_PASSWORD", "")

    if not all([host, name, user, password]):
        raise ValueError(
            "Incomplete database configuration: set DATABASE_URL or all of "
            "DB_HOST, DB_NAME, DB_USER, DB_PASSWORD"
        )
    return f"postgresql://{user}:{password}@{host}:{port}/{name}"


# ---------------------------------------------------------------------------
# Prometheus Metrics
# ---------------------------------------------------------------------------
HTTP_REQUESTS = Counter(
    "taskpulse_http_requests_total",
    "Total HTTP requests handled by TaskPulse API",
    ["method", "endpoint", "status"],
)
HTTP_DURATION = Histogram(
    "taskpulse_http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0),
)
DB_UP = Gauge(
    "taskpulse_db_up",
    "Database connectivity status (1 = up, 0 = down)",
)
DB_QUERY_DURATION = Histogram(
    "taskpulse_db_query_duration_seconds",
    "PostgreSQL query latency in seconds",
    ["operation"],
)
TASKS_TOTAL = Gauge(
    "taskpulse_tasks_total",
    "Current number of tasks by status",
    ["status"],
)
ERRORS_TOTAL = Counter(
    "taskpulse_errors_total",
    "Total application errors by category",
    ["type"],
)


# ---------------------------------------------------------------------------
# Database Helpers
# ---------------------------------------------------------------------------
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tasks (
    id SERIAL PRIMARY KEY,
    title VARCHAR(200) NOT NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'open',
    priority VARCHAR(20) NOT NULL DEFAULT 'medium',
    owner VARCHAR(100) NOT NULL DEFAULT 'sre-team',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""

SEED_TASKS = [
    ("Verify k3s cluster nodes and Traefik ingress", "done", "high", "platform"),
    ("Validate Prometheus alert rules and Alertmanager", "open", "high", "sre-team"),
    ("Inspect Promtail log pipeline in Loki", "open", "medium", "observability"),
    ("Run CrashLoopBackOff failure drill and record TTD", "open", "high", "sre-team"),
]


class TaskRepository:
    def __init__(self, dsn: Optional[str] = None) -> None:
        self._dsn = dsn

    @property
    def dsn(self) -> str:
        if self._dsn is None:
            self._dsn = build_database_url()
        return self._dsn

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(
            self.dsn,
            connect_timeout=DB_CONNECT_TIMEOUT,
            autocommit=True,
        )

    def init_schema(self) -> None:
        with self._connect() as conn:
            with conn.cursor() as cur:
                cur.execute(SCHEMA_SQL)
                cur.execute("SELECT COUNT(*) FROM tasks")
                count = cur.fetchone()[0]
                if count == 0:
                    cur.executemany(
                        "INSERT INTO tasks (title, status, priority, owner) VALUES (%s, %s, %s, %s)",
                        SEED_TASKS,
                    )
                    logger.info("Seeded initial demo tasks into PostgreSQL")
        DB_UP.set(1)
        self.refresh_task_gauges()

    def ping(self) -> bool:
        start = time.perf_counter()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1")
                    cur.fetchone()
            DB_UP.set(1)
            return True
        except Exception as exc:
            DB_UP.set(0)
            ERRORS_TOTAL.labels(type="db_connectivity").inc()
            logger.error("Database ping failed", extra={"error": str(exc)})
            return False
        finally:
            DB_QUERY_DURATION.labels(operation="ping").observe(time.perf_counter() - start)

    def refresh_task_gauges(self) -> None:
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT status, COUNT(*) FROM tasks GROUP BY status")
                    rows = dict(cur.fetchall())
            TASKS_TOTAL.labels(status="open").set(rows.get("open", 0))
            TASKS_TOTAL.labels(status="done").set(rows.get("done", 0))
        except Exception:
            pass

    def list_tasks(self, status: Optional[str] = None) -> list[dict[str, Any]]:
        start = time.perf_counter()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    if status:
                        cur.execute(
                            """
                            SELECT id, title, status, priority, owner, created_at, updated_at
                            FROM tasks WHERE status = %s ORDER BY id DESC
                            """,
                            (status,),
                        )
                    else:
                        cur.execute(
                            """
                            SELECT id, title, status, priority, owner, created_at, updated_at
                            FROM tasks ORDER BY id DESC
                            """
                        )
                    rows = cur.fetchall()
            DB_UP.set(1)
            return [_row_to_task(r) for r in rows]
        except Exception:
            DB_UP.set(0)
            ERRORS_TOTAL.labels(type="db_query").inc()
            raise
        finally:
            DB_QUERY_DURATION.labels(operation="list_tasks").observe(time.perf_counter() - start)

    def create_task(self, title: str, priority: str, owner: str) -> dict[str, Any]:
        start = time.perf_counter()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO tasks (title, status, priority, owner)
                        VALUES (%s, 'open', %s, %s)
                        RETURNING id, title, status, priority, owner, created_at, updated_at
                        """,
                        (title, priority, owner),
                    )
                    row = cur.fetchone()
            DB_UP.set(1)
            self.refresh_task_gauges()
            return _row_to_task(row)
        except Exception:
            DB_UP.set(0)
            ERRORS_TOTAL.labels(type="db_write").inc()
            raise
        finally:
            DB_QUERY_DURATION.labels(operation="create_task").observe(time.perf_counter() - start)

    def update_task(
        self,
        task_id: int,
        title: Optional[str] = None,
        status: Optional[str] = None,
        priority: Optional[str] = None,
        owner: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        fields = []
        values: list[Any] = []
        if title is not None:
            fields.append("title = %s")
            values.append(title)
        if status is not None:
            fields.append("status = %s")
            values.append(status)
        if priority is not None:
            fields.append("priority = %s")
            values.append(priority)
        if owner is not None:
            fields.append("owner = %s")
            values.append(owner)
        if not fields:
            return None
        fields.append("updated_at = NOW()")
        values.append(task_id)

        start = time.perf_counter()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""
                        UPDATE tasks SET {', '.join(fields)}
                        WHERE id = %s
                        RETURNING id, title, status, priority, owner, created_at, updated_at
                        """,
                        tuple(values),
                    )
                    row = cur.fetchone()
            DB_UP.set(1)
            if row is None:
                return None
            self.refresh_task_gauges()
            return _row_to_task(row)
        except Exception:
            DB_UP.set(0)
            ERRORS_TOTAL.labels(type="db_write").inc()
            raise
        finally:
            DB_QUERY_DURATION.labels(operation="update_task").observe(time.perf_counter() - start)

    def delete_task(self, task_id: int) -> bool:
        start = time.perf_counter()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM tasks WHERE id = %s RETURNING id", (task_id,))
                    deleted = cur.fetchone() is not None
            DB_UP.set(1)
            if deleted:
                self.refresh_task_gauges()
            return deleted
        except Exception:
            DB_UP.set(0)
            ERRORS_TOTAL.labels(type="db_write").inc()
            raise
        finally:
            DB_QUERY_DURATION.labels(operation="delete_task").observe(time.perf_counter() - start)

    def stats(self) -> dict[str, Any]:
        start = time.perf_counter()
        try:
            with self._connect() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT status, COUNT(*) FROM tasks GROUP BY status")
                    by_status = dict(cur.fetchall())
                    cur.execute("SELECT priority, COUNT(*) FROM tasks GROUP BY priority")
                    by_priority = dict(cur.fetchall())
            DB_UP.set(1)
            open_count = by_status.get("open", 0)
            done_count = by_status.get("done", 0)
            return {
                "total": open_count + done_count,
                "open": open_count,
                "done": done_count,
                "by_priority": by_priority,
            }
        except Exception:
            DB_UP.set(0)
            ERRORS_TOTAL.labels(type="db_query").inc()
            raise
        finally:
            DB_QUERY_DURATION.labels(operation="stats").observe(time.perf_counter() - start)


def _row_to_task(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "id": row[0],
        "title": row[1],
        "status": row[2],
        "priority": row[3],
        "owner": row[4],
        "created_at": row[5].isoformat() if hasattr(row[5], "isoformat") else str(row[5]),
        "updated_at": row[6].isoformat() if hasattr(row[6], "isoformat") else str(row[6]),
    }


repo = TaskRepository()


# ---------------------------------------------------------------------------
# FastAPI Lifespan & App
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(_: FastAPI):
    if SKIP_DB_INIT:
        logger.info("Skipping DB initialization (SKIP_DB_INIT=true)")
        yield
        return

    # Fail fast if configuration is syntactically invalid (e.g. corrupt DATABASE_URL)
    try:
        _ = build_database_url()
    except ValueError as exc:
        logger.critical("Fatal startup configuration error", extra={"error": str(exc)})
        raise RuntimeError(f"Startup configuration invalid: {exc}") from exc

    last_error: Optional[Exception] = None
    for attempt in range(1, DB_INIT_MAX_RETRIES + 1):
        try:
            repo.init_schema()
            logger.info(
                "TaskPulse API initialized successfully (env=%s, version=%s)",
                APP_ENV,
                APP_VERSION,
            )
            last_error = None
            break
        except Exception as exc:
            last_error = exc
            DB_UP.set(0)
            logger.warning(
                "Database initialization attempt %d/%d failed",
                attempt,
                DB_INIT_MAX_RETRIES,
                extra={"error": str(exc)},
            )
            time.sleep(DB_INIT_RETRY_DELAY)

    if last_error is not None:
        logger.critical(
            "Unable to initialize database after %d attempts; exiting",
            DB_INIT_MAX_RETRIES,
            extra={"error": str(last_error)},
        )
        raise RuntimeError(f"Database init failed: {last_error}") from last_error

    yield
    logger.info("Shutting down TaskPulse API")


app = FastAPI(
    title="TaskPulse API",
    version=APP_VERSION,
    description="Lightweight SRE PoC microservice with PostgreSQL, Prometheus metrics, and JSON logs",
    lifespan=lifespan,
)


@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    start = time.perf_counter()
    endpoint = request.url.path
    if endpoint.startswith("/api/tasks/") and endpoint.count("/") >= 3:
        endpoint = "/api/tasks/{task_id}"

    try:
        response = await call_next(request)
        status = response.status_code
    except Exception as exc:
        status = 500
        ERRORS_TOTAL.labels(type="unhandled_exception").inc()
        duration = time.perf_counter() - start
        HTTP_REQUESTS.labels(method=request.method, endpoint=endpoint, status=str(status)).inc()
        HTTP_DURATION.labels(method=request.method, endpoint=endpoint).observe(duration)
        logger.error(
            "Unhandled request exception",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": status,
                "duration_ms": round(duration * 1000, 2),
                "error": str(exc),
                "client_ip": request.client.host if request.client else "unknown",
            },
        )
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    duration = time.perf_counter() - start
    HTTP_REQUESTS.labels(method=request.method, endpoint=endpoint, status=str(status)).inc()
    HTTP_DURATION.labels(method=request.method, endpoint=endpoint).observe(duration)

    if request.url.path not in ("/metrics", "/healthz"):
        level = logging.ERROR if status >= 500 else (logging.WARNING if status >= 400 else logging.INFO)
        logger.log(
            level,
            "HTTP request completed",
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": status,
                "duration_ms": round(duration * 1000, 2),
                "client_ip": request.client.host if request.client else "unknown",
            },
        )
    return response


# ---------------------------------------------------------------------------
# Request Models
# ---------------------------------------------------------------------------
class TaskCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    priority: Literal["low", "medium", "high"] = "medium"
    owner: str = Field(default="sre-team", min_length=1, max_length=100)


class TaskUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=200)
    status: Optional[Literal["open", "done"]] = None
    priority: Optional[Literal["low", "medium", "high"]] = None
    owner: Optional[str] = Field(default=None, min_length=1, max_length=100)


# ---------------------------------------------------------------------------
# Health, Metrics & API Endpoints
# ---------------------------------------------------------------------------
@app.get("/healthz")
def healthz():
    return {"status": "ok", "service": "taskpulse-api"}


@app.get("/readyz")
def readyz():
    if repo.ping():
        return {"status": "ready", "database": "connected"}
    return JSONResponse(
        status_code=503,
        content={"status": "not_ready", "database": "unreachable"},
    )


@app.get("/metrics")
def metrics():
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/api/info")
def api_info():
    db_ok = repo.ping()
    return {
        "service": "taskpulse-api",
        "version": APP_VERSION,
        "environment": APP_ENV,
        "pod": os.getenv("HOSTNAME", socket.gethostname()),
        "database": "connected" if db_ok else "unreachable",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/tasks")
def list_tasks(status: Optional[Literal["open", "done"]] = Query(default=None)):
    try:
        items = repo.list_tasks(status=status)
        return {"items": items, "count": len(items)}
    except Exception as exc:
        logger.error("Failed to list tasks", extra={"error": str(exc)})
        raise HTTPException(status_code=503, detail="Database unavailable")


@app.post("/api/tasks", status_code=201)
def create_task(payload: TaskCreate):
    try:
        task = repo.create_task(
            title=payload.title.strip(),
            priority=payload.priority,
            owner=payload.owner.strip(),
        )
        logger.info("Created task id=%s priority=%s", task["id"], task["priority"])
        return task
    except Exception as exc:
        logger.error("Failed to create task", extra={"error": str(exc)})
        raise HTTPException(status_code=503, detail="Database unavailable")


@app.patch("/api/tasks/{task_id}")
def update_task(task_id: int, payload: TaskUpdate):
    try:
        updated = repo.update_task(
            task_id=task_id,
            title=payload.title.strip() if payload.title is not None else None,
            status=payload.status,
            priority=payload.priority,
            owner=payload.owner.strip() if payload.owner is not None else None,
        )
    except Exception as exc:
        logger.error("Failed to update task id=%s", task_id, extra={"error": str(exc)})
        raise HTTPException(status_code=503, detail="Database unavailable")

    if updated is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return updated


@app.delete("/api/tasks/{task_id}", status_code=204)
def delete_task(task_id: int):
    try:
        deleted = repo.delete_task(task_id)
    except Exception as exc:
        logger.error("Failed to delete task id=%s", task_id, extra={"error": str(exc)})
        raise HTTPException(status_code=503, detail="Database unavailable")

    if not deleted:
        raise HTTPException(status_code=404, detail="Task not found")
    return Response(status_code=204)


@app.get("/api/stats")
def get_stats():
    try:
        return repo.stats()
    except Exception as exc:
        logger.error("Failed to compute stats", extra={"error": str(exc)})
        raise HTTPException(status_code=503, detail="Database unavailable")
