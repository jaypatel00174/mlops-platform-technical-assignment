#!/usr/bin/env python3
"""Smoke test: run the acceptance scenario against a running stack.

    make stack-up
    python3 scripts/smoke_test.py            # or: make smoke
    SMOKE_BASE_URL=http://host:8080 python3 scripts/smoke_test.py

It signs in as each persona through the development sign-in, so it needs a stack started with
the defaults (APP_ENV=local). It uses only the standard library and a fresh model id per run, so
it can be repeated against the same database.

What it proves is that the pieces are wired together: web server, API, database, migrations,
worker, approvals, policy, idempotency, monitoring and rollback. Detailed behaviour is covered by
the unit and API tests.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import UTC, datetime
from typing import Any

BASE = os.environ.get("SMOKE_BASE_URL", "http://localhost:8080").rstrip("/")
API = f"{BASE}/api/v1"
DEADLINE_SECONDS = int(os.environ.get("SMOKE_TIMEOUT", "120"))

RUN = uuid.uuid4().hex[:8]
MODEL = f"smoke-{RUN}"
DIGEST = "sha256:" + "a" * 64

passed = 0


class Failure(Exception):
    pass


def step(message: str) -> None:
    print(f"\n{message}")


def ok(message: str) -> None:
    global passed
    passed += 1
    print(f"  ok  {message}")


def check(condition: bool, message: str, detail: Any = None) -> None:
    if not condition:
        extra = f"\n      got: {detail}" if detail is not None else ""
        raise Failure(f"{message}{extra}")
    ok(message)


def call(
    method: str,
    url: str,
    token: str | None = None,
    body: Any = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, Any, dict[str, str]]:
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(url, data=data, method=method)  # noqa: S310
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    for key, value in (headers or {}).items():
        request.add_header(key, value)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310
            raw = response.read()
            status, reply_headers = response.status, dict(response.headers.items())
    except urllib.error.HTTPError as error:
        raw = error.read()
        status, reply_headers = error.code, dict(error.headers.items())
    try:
        payload: Any = json.loads(raw) if raw else None
    except ValueError:
        payload = raw.decode(errors="replace")
    return status, payload, {k.lower(): v for k, v in reply_headers.items()}


def wait_until(label: str, probe: Any, timeout: float = DEADLINE_SECONDS) -> Any:
    end = time.monotonic() + timeout
    last: Any = None
    while time.monotonic() < end:
        try:
            result = probe()
            if result:
                return result
        except (urllib.error.URLError, ConnectionError, TimeoutError) as error:
            last = error
        time.sleep(1.5)
    raise Failure(f"timed out waiting for {label}" + (f" ({last})" if last else ""))


def sign_in(subject: str, role: str) -> str:
    status, body, _ = call("POST", f"{API}/dev/token", body={"subject": subject, "roles": [role]})
    if status != 200:
        raise Failure(
            f"development sign-in failed with {status}: {body}. "
            "The stack must run with APP_ENV=local and AUTH_BACKEND=dev_jwt."
        )
    return str(body["access_token"])


def version_body(version: str) -> dict[str, Any]:
    return {
        "version": version,
        "algorithm": "gradient-boosting",
        "artifact_uri": f"s3://models/{MODEL}/{version}",
        "artifact_digest": DIGEST,
        "training_data_ref": f"s3://datasets/{MODEL}/2026-06",
        "metadata": {"accuracy": 0.93},
        "tags": ["smoke"],
    }


def deploy(token: str, version: str, environment: str, key: str | None = None) -> tuple[int, Any, dict[str, str]]:
    return call(
        "POST",
        f"{API}/deployments",
        token,
        {"model_id": MODEL, "version": version, "environment": environment},
        {"Idempotency-Key": key or f"smoke-{RUN}-{version}-{environment}"},
    )


def settle(token: str, deployment_id: str) -> dict[str, Any]:
    def probe() -> Any:
        status, body, _ = call("GET", f"{API}/deployments/{deployment_id}", token)
        return body if status == 200 and body["status"] in {"SUCCEEDED", "FAILED", "ROLLED_BACK"} else None

    return wait_until(f"deployment {deployment_id} to finish", probe)  # type: ignore[no-any-return]


def sample(version: str, error_rate: float, environment: str = "production") -> dict[str, Any]:
    return {
        "model_id": MODEL,
        "version": version,
        "environment": environment,
        "ts": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "latency_ms": 92.0,
        "throughput_rpm": 1100.0,
        "error_rate": error_rate,
        "quality_score": 0.9,
        "drift_score": 0.1,
        "availability": 99.8,
    }


def run() -> None:
    step("The stack is up")
    wait_until("the web server", lambda: call("GET", f"{BASE}/healthz")[0] == 200)
    wait_until("the API to be ready", lambda: call("GET", f"{BASE}/health/ready")[0] == 200)
    ok("the web server answers and the API reports ready (database and migrations)")

    status, page, headers = call("GET", f"{BASE}/")
    check(status == 200 and "<app-root" in str(page), "the web UI is served")
    check(headers.get("x-content-type-options") == "nosniff", "security headers are set")
    status, body, _ = call("GET", f"{BASE}/health")
    check(status == 200 and body["status"] == "ready", "GET /health answers through the web tier", body)
    status, _, _ = call("GET", f"{BASE}/metrics")
    check(status == 404, "operator metrics are not exposed through the web tier")
    status, page, _ = call("GET", f"{BASE}/models/anything")
    check(status == 200 and "<app-root" in str(page), "in-app routes fall back to the UI")
    status, body, _ = call("GET", f"{API}/models")
    check(status == 401 and body["code"] == "UNAUTHENTICATED", "the API refuses calls without a token")

    step("Sign in as each person")
    alice = sign_in("alice", "ml-engineer")
    bob = sign_in("bob", "approver")
    carol = sign_in("carol", "release-manager")
    vera = sign_in("vera", "viewer")
    agent = sign_in("metrics-agent", "service")
    ok("alice (ml-engineer), bob (approver), carol (release-manager), vera (viewer), agent (service)")

    step("1. Register a model with two versions (alice)")
    status, body, _ = call(
        "POST",
        f"{API}/models",
        alice,
        {"id": MODEL, "name": f"Smoke {RUN}", "owner": "Platform Team", "framework": "scikit-learn", "tags": ["smoke"]},
    )
    check(status == 201, "model registered", body)
    for version in ("1.0.0", "2.0.0"):
        status, body, _ = call("POST", f"{API}/models/{MODEL}/versions", alice, version_body(version))
        check(status == 201 and body["stage"] == "DRAFT", f"version {version} registered as a draft", body)
        status, body, _ = call("POST", f"{API}/models/{MODEL}/versions/{version}/validate", alice)
        check(status == 200 and body["stage"] == "VALIDATED", f"version {version} validated", body)

    step("2. Policy and permissions hold")
    status, body, _ = deploy(alice, "2.0.0", "staging")
    check(
        status == 409 and body["code"] == "POLICY_VIOLATION" and body["details"]["reason"] == "NOT_APPROVED",
        "an unapproved version cannot be deployed",
        body,
    )
    status, body, _ = call("POST", f"{API}/models/{MODEL}/versions/1.0.0/approve", alice, {})
    check(status == 403, "an ML engineer cannot approve", body)
    status, body, _ = deploy(vera, "2.0.0", "dev")
    check(status == 403, "a viewer cannot deploy", body)

    step("3. Approve (bob)")
    for version in ("1.0.0", "2.0.0"):
        status, body, _ = call(
            "POST", f"{API}/models/{MODEL}/versions/{version}/approve", bob, {"comment": "smoke test"}
        )
        check(status == 200 and body["approval_status"] == "APPROVED", f"version {version} approved", body)

    status, body, _ = deploy(carol, "1.0.0", "production")
    check(
        status == 409 and body["details"]["reason"] == "PRIOR_ENVIRONMENT_NOT_SUCCEEDED",
        "production needs a successful staging deployment first",
        body,
    )
    status, body, _ = deploy(alice, "1.0.0", "production")
    check(status == 403, "an ML engineer cannot deploy to production", body)

    step("4. Deploy to staging (alice), asynchronously and idempotently")
    status, accepted, headers = deploy(alice, "1.0.0", "staging")
    check(status == 202 and accepted["status"] == "REQUESTED", "202 Accepted, recorded as REQUESTED", accepted)
    check(headers.get("location", "").endswith(accepted["deployment_id"]), "Location points at the deployment")
    again_status, again, again_headers = deploy(alice, "1.0.0", "staging")
    check(
        again_status == 202
        and again["deployment_id"] == accepted["deployment_id"]
        and again_headers.get("idempotent-replayed") == "true",
        "the same request again is replayed, not duplicated",
        again,
    )
    done = settle(alice, accepted["deployment_id"])
    check(done["status"] == "SUCCEEDED" and done["attempt"] == 1, "the worker deployed it (SUCCEEDED)", done)
    status, version, _ = call("GET", f"{API}/models/{MODEL}/versions/1.0.0", alice)
    check(version["stage"] == "STAGING", "the version was promoted to STAGING", version)

    status, accepted, _ = deploy(alice, "2.0.0", "staging")
    check(status == 202, "version 2.0.0 requested for staging", accepted)
    check(settle(alice, accepted["deployment_id"])["status"] == "SUCCEEDED", "version 2.0.0 is in staging")

    step("5. Deploy to production (carol)")
    for version in ("1.0.0", "2.0.0"):
        status, accepted, _ = deploy(carol, version, "production")
        check(status == 202, f"version {version} requested for production", accepted)
        finished = settle(carol, accepted["deployment_id"])
        check(finished["status"] == "SUCCEEDED", f"version {version} is live in production", finished)
        live = finished
    status, bindings, _ = call("GET", f"{API}/environments/production/bindings", vera)
    mine = [b for b in bindings["items"] if b["model_id"] == MODEL]
    check(
        len(mine) == 1 and mine[0]["current_deployment_id"] == live["deployment_id"],
        "production now serves version 2.0.0 (and a viewer can see it)",
        mine,
    )

    step("6. Monitoring")
    status, body, _ = call("POST", f"{API}/metrics", alice, {"samples": [sample("2.0.0", 0.004)]})
    check(status == 403, "only the service role can send metrics", body)
    # An agent reports every environment its version is live in: 2.0.0 serves staging and production.
    batch = {
        "samples": [
            sample("2.0.0", 0.004),
            sample("2.0.0", 0.004, "staging"),
            sample("1.0.0", 0.006),
        ]
    }
    status, body, _ = call("POST", f"{API}/metrics", agent, batch)
    check(status == 202 and body["inserted"] == 3, "a batch of metrics is accepted", body)
    status, body, _ = call("POST", f"{API}/metrics", agent, batch)
    check(status == 202 and body["duplicates"] == 3, "sending it again stores nothing twice", body)
    status, body, _ = call("GET", f"{API}/models/{MODEL}/status", vera)
    check(status == 200 and body["status"] == "HEALTHY", "the model is HEALTHY", body)
    status, body, _ = call(
        "GET", f"{API}/models/{MODEL}/metrics?version=2.0.0&environment=production&resolution=raw", vera
    )
    check(status == 200 and body["summary"]["count"] == 1, "the metric series can be read", body)
    status, body, _ = call(
        "GET", f"{API}/models/{MODEL}/versions/compare?a=1.0.0&b=2.0.0&environment=production", vera
    )
    check(status == 200 and body["deltas"] is not None, "two versions can be compared", body)

    step("7. Roll back production (carol)")
    status, rollback, _ = call("POST", f"{API}/deployments/{live['deployment_id']}/rollback", carol)
    check(
        status == 202 and rollback["type"] == "ROLLBACK" and rollback["version"] == "1.0.0",
        "a rollback of 2.0.0 to 1.0.0 is requested",
        rollback,
    )
    finished = settle(carol, rollback["deployment_id"])
    check(finished["status"] == "SUCCEEDED", "the rollback completed", finished)
    status, original, _ = call("GET", f"{API}/deployments/{live['deployment_id']}", vera)
    check(original["status"] == "ROLLED_BACK", "the deployment it reversed is marked ROLLED_BACK", original)

    step("8. History is recorded")
    status, timeline, _ = call("GET", f"{API}/deployments/{live['deployment_id']}/events", vera)
    actions = [event["action"] for event in timeline["events"]]
    check("deployment.requested" in actions and "deployment.succeeded" in actions, "a deployment has a timeline", actions)
    status, audit, _ = call(
        "GET", f"{API}/audit-events?entity_type=model_version&entity_id={MODEL}@2.0.0", bob
    )
    trail = [event["action"] for event in audit["items"]]
    check(
        trail[:3] == ["version.registered", "version.validated", "version.approved"],
        "the audit trail shows who registered, validated and approved",
        trail,
    )
    status, body, _ = call("GET", f"{API}/models/no-such-model", alice)
    check(
        status == 404 and body["code"] == "NOT_FOUND" and body["correlation_id"],
        "errors carry a code and a correlation id",
        body,
    )


def main() -> int:
    print(f"Smoke test against {BASE} (model {MODEL})")
    started = time.monotonic()
    try:
        run()
    except Failure as failure:
        print(f"\nFAILED: {failure}\n  ({passed} checks passed before this)")
        return 1
    print(f"\nAll {passed} checks passed in {time.monotonic() - started:.0f}s.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
