"""Operator metrics (`/metrics`) and the brief's `/health` endpoint."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from mlops.deployment.application.worker import DeploymentWorker
from mlops.platform.db import make_engine, make_session_factory
from support.api import AdjustableClock
from support.deployments import (
    Headers,
    deploy_and_settle,
    release_version,
    request_deployment,
)

pytestmark = pytest.mark.integration


def scrape(client: TestClient) -> str:
    response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    return response.text


def value(text: str, name: str, **labels: str) -> float:
    """The value of one series in Prometheus text format."""
    wanted = ",".join(f'{key}="{val}"' for key, val in labels.items())
    pattern = (
        rf"^{re.escape(name)}{{{re.escape(wanted)}}} ([0-9.e+-]+)$"
        if labels
        else rf"^{name} ([0-9.e+-]+)$"
    )
    match = re.search(pattern, text, flags=re.MULTILINE)
    assert match, f"{name}{{{wanted}}} not found in:\n{text}"
    return float(match.group(1))


# ------------------------------------------------------------------------------ HTTP series


def test_requests_are_counted_by_route_template_not_by_raw_path(
    client: TestClient, alice: Headers
) -> None:
    client.get("/api/v1/models/pump-failure-predictor", headers=alice)  # a 404 on an unknown id
    client.get("/api/v1/models/another-model", headers=alice)

    text = scrape(client)

    assert 'route="/api/v1/models/{model_id}"' in text
    assert (
        "pump-failure-predictor" not in text
    )  # ids never become labels: cardinality stays bounded
    assert (
        value(
            text,
            "http_requests_total",
            method="GET",
            route="/api/v1/models/{model_id}",
            status="404",
        )
        == 2
    )


def test_unknown_paths_share_one_label(client: TestClient) -> None:
    for path in ("/wp-admin", "/.env", "/random/scan/1"):
        client.get(path)

    text = scrape(client)

    assert value(text, "http_requests_total", method="GET", route="unmatched", status="404") == 3
    assert "wp-admin" not in text


def test_request_duration_is_a_histogram(client: TestClient) -> None:
    client.get("/health/live")

    text = scrape(client)

    assert (
        'http_request_duration_seconds_bucket{le="0.005",method="GET",route="/health/live"}' in text
    )
    assert (
        value(text, "http_request_duration_seconds_count", method="GET", route="/health/live") >= 1
    )


def test_server_errors_are_counted_as_such(app_factory: Callable[..., Any]) -> None:
    app = app_factory()

    @app.get("/boom")
    def boom() -> None:
        raise RuntimeError("unexpected")

    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/boom").status_code == 500
        text = scrape(client)

    assert value(text, "http_requests_total", method="GET", route="/boom", status="500") == 1


# --------------------------------------------------------------------- the state of the work


def test_deployments_and_failures_are_reported_from_the_database(
    client: TestClient,
    worker: DeploymentWorker,
    clock: AdjustableClock,
    alice: Headers,
    bob: Headers,
) -> None:
    release_version(client, alice, bob, "1.0.0")
    release_version(client, alice, bob, "2.0.0", artifact_uri="s3://models/pump/2.0.0?sim=reject")
    deploy_and_settle(client, worker, clock, alice, "1.0.0", "dev", key="key-ok-0001")
    deploy_and_settle(client, worker, clock, alice, "2.0.0", "staging", key="key-bad-001")

    text = scrape(client)

    assert value(text, "deployments", status="SUCCEEDED") == 1
    assert value(text, "deployments", status="FAILED") == 1
    assert value(text, "deployments", status="DEPLOYING") == 0  # absent states read as zero
    assert value(text, "deployment_failures", failure_class="PERMANENT_RUNTIME") == 1
    assert value(text, "deployment_failures", failure_class="TRANSIENT") == 0
    assert value(text, "outbox_events", status="DONE") == 2
    assert value(text, "database_up") == 1


def test_the_age_of_the_oldest_waiting_work_shows_a_stalled_queue(
    client: TestClient,
    clock: AdjustableClock,
    alice: Headers,
    bob: Headers,
) -> None:
    release_version(client, alice, bob, "2.0.0")
    request_deployment(client, alice, "2.0.0")  # no worker is running

    assert value(scrape(client), "outbox_oldest_due_age_seconds") == 0
    clock.advance(seconds=90)

    text = scrape(client)

    assert value(text, "outbox_oldest_due_age_seconds") == 90
    assert value(text, "outbox_events", status="PENDING") == 1
    assert value(text, "deployments", status="REQUESTED") == 1


def test_an_empty_system_reports_zeros_not_gaps(client: TestClient) -> None:
    text = scrape(client)

    assert value(text, "deployments", status="SUCCEEDED") == 0
    assert value(text, "outbox_oldest_due_age_seconds") == 0


def test_a_database_outage_does_not_break_the_endpoint(
    app_factory: Callable[..., Any], tmp_path: Path
) -> None:
    unreachable = make_session_factory(
        make_engine(f"sqlite+pysqlite:///{tmp_path / 'no-such-dir' / 'db.sqlite'}")
    )
    with TestClient(app_factory(session_factory=unreachable)) as broken:
        text = scrape(broken)

    assert value(text, "database_up") == 0
    assert "deployments{" not in text  # nothing invented while the database is unreachable


def test_metrics_are_not_part_of_the_published_contract(client: TestClient) -> None:
    assert "/metrics" not in client.get("/openapi.json").json()["paths"]


# ---------------------------------------------------------------------------------- /health


def test_health_answers_like_readiness(client: TestClient) -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ready", "checks": {"database": "ok", "schema": "ok"}}


def test_health_is_503_when_the_database_is_unreachable(
    app_factory: Callable[..., Any], tmp_path: Path
) -> None:
    unreachable = make_session_factory(
        make_engine(f"sqlite+pysqlite:///{tmp_path / 'no-such-dir' / 'db.sqlite'}")
    )
    with TestClient(app_factory(session_factory=unreachable)) as broken:
        response = broken.get("/health")

    assert response.status_code == 503
    assert response.json()["code"] == "NOT_READY"
