# ADR-004: Standards-first observability and failure classification

## Status
Proposed

## Context
Operators need to answer "what failed, for whom, why, and is it getting worse" quickly. The platform must run in unknown environments, so telemetry cannot depend on one vendor. Not every failure deserves a page: a rejected deployment because a version was not approved is expected behaviour; a database error is an incident.

## Decision
- **Logs:** structured JSON (structlog) with `correlation_id`, `tenant`, `model_id`, `deployment_id`. A middleware accepts or generates `X-Correlation-ID` and stores it in context.
- **Metrics:** Prometheus exposition format on `/metrics` (not exposed through the public gateway). Core series as built: `http_requests_total` and `http_request_duration_seconds` (labelled by route template), plus gauges read from the database at scrape time (`deployments{status}`, `deployment_failures{failure_class}`, `outbox_events{status}`, `outbox_oldest_due_age_seconds`, `database_up`) so one scrape of the API also shows what the workers are doing. See [observability.md](../observability.md).
- **Traces:** OpenTelemetry (OTLP) with FastAPI and SQLAlchemy instrumentation. Trace context is stored in the outbox payload so worker spans join the originating request. Collector fan-out is configuration, not code.
- **Health:** `/health/live` and `/health/ready` (database, migration head, worker heartbeat).
- **Failure classification:** `POLICY`, `VALIDATION`, `TRANSIENT`, `PERMANENT_RUNTIME`, `INTERNAL`. The class is stored on the deployment, exposed in the API, used for retry decisions and for alert routing.
- **SLOs and alerting:** burn-rate alerts on availability and deployment start latency; alert rules and dashboards stored in Git (`ops/`).

```mermaid
flowchart LR
    f["Failure recorded<br/>with failure_class"] --> c{"Class"}
    c -->|"POLICY, VALIDATION"| u["User-facing error<br/>no page"]
    c -->|"TRANSIENT"| r["Automatic retry<br/>alert only if budget is exhausted or rate spikes"]
    c -->|"PERMANENT_RUNTIME"| m["Ticket for the model owner"]
    c -->|"INTERNAL"| p["Page the platform team"]
    log["JSON log with correlation ID"] --- f
    f --> met["Metric deployments_total<br/>labels: status, failure_class"]
    met --> burn["Burn-rate alert rules"]
```

## Alternatives Considered
| Alternative | Why not |
|---|---|
| A single vendor APM SDK | Lock-in; conflicts with platform-agnostic goal. |
| Logs only | No aggregation, no alerting on rates. |
| Unstructured logs | Cannot be filtered by correlation ID or deployment. |
| Treat every failure the same | Alert fatigue; retry policy cannot differ by cause. |

## Consequences
### Positive
- Works with any OTLP and Prometheus-compatible backend.
- One correlation ID links UI error, API log, outbox event and worker log.
- Retry and paging decisions are data-driven.

### Negative
- OpenTelemetry adds dependencies and some overhead; tracing is optional and can be disabled by configuration.
- Label cardinality must be controlled (no per-model labels on high-volume series).
- Dashboards and rules are extra artifacts to maintain.

## Follow-up Actions
- Define metric names and labels in one module and test that `/metrics` exposes them.
- Ship Prometheus rules in `ops/` (done, unit-tested with `promtool`). A Grafana dashboard is proposed in [observability.md](../observability.md) as queries rather than shipped JSON.
- Add a log-schema test to ensure required fields are present.
