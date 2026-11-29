"""Prometheus metrics for operators: `GET /metrics` in the standard text format.

Two kinds of numbers are exposed, chosen so that one scrape of the API describes the whole system:

* HTTP traffic seen by this process (request count and duration, labelled by route template,
  never by raw path, so the number of series stays bounded).
* The state of the work, read from the database at scrape time: deployments by status, failed
  deployments by failure class, outbox events by status, and how long the oldest due event has
  waited. These come from the shared database, so they show what every worker is doing and no
  worker needs a port of its own. A rising `outbox_oldest_due_age_seconds` means work is queueing
  faster than workers drain it, and is the signal to alert on.

The endpoint is unauthenticated because it belongs on the internal network: the web tier does not
forward it (see frontend/nginx.conf).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime

from fastapi import APIRouter, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from prometheus_client.core import GaugeMetricFamily
from prometheus_client.registry import Collector
from sqlalchemy import bindparam, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.types import Scope

from mlops.kernel.ports import Clock
from mlops.platform.db import UTCDateTime

# Request duration buckets in seconds: most calls are a few milliseconds.
_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

DEPLOYMENT_STATUSES = ("REQUESTED", "VALIDATING", "DEPLOYING", "SUCCEEDED", "FAILED", "ROLLED_BACK")
FAILURE_CLASSES = ("POLICY", "VALIDATION", "TRANSIENT", "PERMANENT_RUNTIME", "INTERNAL")
OUTBOX_STATUSES = ("PENDING", "CLAIMED", "DONE", "DEAD")


def route_label(scope: Scope) -> str:
    """The route template ("/api/v1/models/{model_id}"), or "unmatched" for 404s and scanners."""
    route = scope.get("route")
    path = getattr(route, "path", None)
    return str(path) if path else "unmatched"


class HttpMetrics:
    def __init__(self, registry: CollectorRegistry) -> None:
        self._requests = Counter(
            "http_requests_total",
            "HTTP requests handled, by route template and status code",
            ["method", "route", "status"],
            registry=registry,
        )
        self._duration = Histogram(
            "http_request_duration_seconds",
            "HTTP request duration in seconds, by route template",
            ["method", "route"],
            buckets=_BUCKETS,
            registry=registry,
        )

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        self._requests.labels(method, route, str(status)).inc()
        self._duration.labels(method, route).observe(seconds)


class WorkState(Collector):
    """Reads deployment and queue state from the database each time Prometheus scrapes."""

    def __init__(self, session_factory: sessionmaker[Session], clock: Clock) -> None:
        self._session_factory = session_factory
        self._clock = clock

    def collect(self) -> Iterable[GaugeMetricFamily]:
        up = GaugeMetricFamily("database_up", "1 if the metrics endpoint could read the database")
        deployments = GaugeMetricFamily(
            "deployments", "Deployments by current status", labels=["status"]
        )
        failures = GaugeMetricFamily(
            "deployment_failures",
            "Deployments currently FAILED, by failure class",
            labels=["failure_class"],
        )
        outbox = GaugeMetricFamily("outbox_events", "Outbox events by status", labels=["status"])
        oldest = GaugeMetricFamily(
            "outbox_oldest_due_age_seconds",
            "Seconds the oldest due, unclaimed outbox event has waited (0 when none)",
        )
        try:
            with self._session_factory() as session:
                self._fill(session, deployments, failures, outbox, oldest)
            up.add_metric([], 1)
            yield from (up, deployments, failures, outbox, oldest)
        except SQLAlchemyError:
            up.add_metric([], 0)
            yield up

    def _fill(
        self,
        session: Session,
        deployments: GaugeMetricFamily,
        failures: GaugeMetricFamily,
        outbox: GaugeMetricFamily,
        oldest: GaugeMetricFamily,
    ) -> None:
        by_status = _counts(session, "SELECT status, COUNT(*) FROM deployment GROUP BY status")
        for status in DEPLOYMENT_STATUSES:  # a missing status is a zero, not a gap in the graph
            deployments.add_metric([status], by_status.get(status, 0))

        by_class = _counts(
            session,
            "SELECT failure_class, COUNT(*) FROM deployment "
            "WHERE status = 'FAILED' AND failure_class IS NOT NULL GROUP BY failure_class",
        )
        for failure_class in FAILURE_CLASSES:
            failures.add_metric([failure_class], by_class.get(failure_class, 0))

        events = _counts(session, "SELECT status, COUNT(*) FROM outbox_event GROUP BY status")
        for status in OUTBOX_STATUSES:
            outbox.add_metric([status], events.get(status, 0))

        now = self._clock.now()
        # Bound and read back with the project's own timestamp type, which is timezone-safe on
        # every database (SQLite would otherwise hand back plain text).
        waiting: datetime | None = session.execute(
            text(
                "SELECT MIN(available_at) AS oldest FROM outbox_event "
                "WHERE status = 'PENDING' AND available_at <= :now"
            )
            .bindparams(bindparam("now", value=now, type_=UTCDateTime()))
            .columns(oldest=UTCDateTime())
        ).scalar()
        oldest.add_metric([], max((now - waiting).total_seconds(), 0.0) if waiting else 0.0)


def _counts(session: Session, sql: str) -> dict[str, int]:
    """Rows of (label, count) as a dict."""
    return {str(label): int(count) for label, count in session.execute(text(sql)).all()}


def build_metrics(
    session_factory: sessionmaker[Session], clock: Clock
) -> tuple[CollectorRegistry, HttpMetrics]:
    """A registry of its own per app, so tests and multiple apps never clash on global state."""
    registry = CollectorRegistry()
    http = HttpMetrics(registry)
    registry.register(WorkState(session_factory, clock))
    return registry, http


def build_metrics_router(registry: CollectorRegistry) -> APIRouter:
    router = APIRouter(tags=["health"])

    @router.get("/metrics", include_in_schema=False)
    def metrics() -> Response:
        return Response(generate_latest(registry), media_type=CONTENT_TYPE_LATEST)

    return router
