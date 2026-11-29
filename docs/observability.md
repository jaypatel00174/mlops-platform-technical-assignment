# Observability

What the platform tells an operator about itself, what is built, and the dashboard that would use it.
The design is in [architecture.md](architecture.md) section 10 and
[ADR-004](adr/ADR-004-standards-first-observability.md): standard formats first, so any monitoring
stack can consume them.

## What is built

| Signal | What you get | Where |
|---|---|---|
| **Structured logs** | One JSON object per line with level, timestamp, event name and the correlation id. Request lines carry method, route, status and duration | `platform/logging.py`, `platform/middleware.py` |
| **Correlation ids** | Every request has one: taken from `X-Correlation-ID` if it looks like an id, otherwise generated. It is returned on every response, put on every log line, written into audit entries and into the outbox event, so **the worker's logs for a deployment carry the id of the request that asked for it** | middleware, `deployment/application/services.py`, worker |
| **Metrics** | Prometheus text format at `GET /metrics` on the API (internal only; the web tier answers 404) | `platform/metrics.py` |
| **Health** | `GET /health/live` (process is up), `GET /health/ready` and `GET /health` (database answers, schema at the expected revision) | `platform/health.py` |
| **Failure classification** | Every failed deployment carries a class: `POLICY`, `VALIDATION`, `TRANSIENT`, `PERMANENT_RUNTIME`, `INTERNAL`. It decides whether the platform retries by itself and who looks at it | `deployment/domain/failure.py` |
| **Audit trail** | Who did what, with before and after, append-only | `governance` module, `GET /api/v1/audit-events` |
| **Deployment timeline** | Attempts and every state change per deployment, for people | `GET /api/v1/deployments/{id}/events`, the UI |

### Metric catalogue

| Metric | Type | Labels | Meaning |
|---|---|---|---|
| `http_requests_total` | counter | `method`, `route`, `status` | Requests handled. `route` is the template (`/api/v1/models/{model_id}`), never the raw path, so cardinality stays bounded; unknown paths share `unmatched` |
| `http_request_duration_seconds` | histogram | `method`, `route` | Request duration |
| `deployments` | gauge | `status` | Deployments by current status. Every status is always present, zero when none |
| `deployment_failures` | gauge | `failure_class` | Deployments currently `FAILED`, by class |
| `outbox_events` | gauge | `status` | Work notes: `PENDING`, `CLAIMED`, `DONE`, `DEAD` |
| `outbox_oldest_due_age_seconds` | gauge | none | How long the oldest due, unclaimed event has waited. **The signal that workers are not keeping up** |
| `database_up` | gauge | none | 1 if the endpoint could read the database. Read failures never break the scrape |

The deployment and queue gauges are read from the database at scrape time. They describe what every
worker is doing, so the workers need no port of their own and the numbers cannot disagree with the
data.

## Operational dashboard proposal

Four rows, each answering one question. The queries use the metrics above; nothing here needs a
metric that does not exist.

**1. Is the platform up and fast?**

| Panel | Query |
|---|---|
| Request rate | `sum by (status) (rate(http_requests_total[5m]))` |
| Error ratio | `sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))` |
| p95 latency | `histogram_quantile(0.95, sum by (le) (rate(http_request_duration_seconds_bucket[5m])))` |
| Slowest routes | `topk(5, histogram_quantile(0.95, sum by (le, route) (rate(http_request_duration_seconds_bucket[5m]))))` |
| Database reachable | `database_up` |

**2. Is work flowing?**

| Panel | Query |
|---|---|
| Queue age (alert at 120 s) | `outbox_oldest_due_age_seconds` |
| Events by status | `outbox_events` |
| Dead events (should be 0) | `outbox_events{status="DEAD"}` |
| In flight now | `sum(deployments{status=~"REQUESTED\|VALIDATING\|DEPLOYING"})` |

**3. Are deployments succeeding?**

| Panel | Query |
|---|---|
| Deployments by status | `deployments` |
| Failures by class | `deployment_failures` |
| Failed in the last 30 minutes | `delta(deployments{status="FAILED"}[30m])` |
| Platform faults (should be 0) | `deployment_failures{failure_class="INTERNAL"}` |

**4. Are the models healthy?** This row comes from the product, not from Prometheus: the UI's
Overview shows the fleet donut (healthy, degraded, critical, stale, no data) and a "needs
attention" list built from `GET /api/v1/models/{id}/status`. A model-health metric exported to
Prometheus is a natural next step; today the platform decides health when asked.

## Alerts

[`ops/prometheus/alerts.yml`](../ops/prometheus/alerts.yml) holds ten rules over those metrics, each
with a plain-language summary and a pointer to the runbook in [operations.md](operations.md):

| Alert | Fires when | Severity |
|---|---|---|
| `MlopsApiDown` | The API cannot be scraped for 2 minutes | critical |
| `MlopsDatabaseUnreachable` | `database_up == 0` for 2 minutes | critical |
| `MlopsHigh5xxRate` | More than 5% of requests fail with a server error for 10 minutes | warning |
| `MlopsSlowRequests` | p95 over 1 second for 10 minutes | warning |
| `MlopsDeploymentQueueStalled` / `...Critical` | Oldest waiting work is older than 2 / 10 minutes | warning / critical |
| `MlopsDeadOutboxEvents` | An event was given up on | warning |
| `MlopsDeploymentsStuck` | Something has been validating or deploying for 15 minutes without a break | warning |
| `MlopsDeploymentFailureSpike` | More than 3 deployments failed in 30 minutes | warning |
| `MlopsInternalFailures` | A deployment failed with a platform fault | warning |

The rules are validated and unit-tested with `promtool` (`make ops-validate`). One of those tests
caught a real mistake in the "stuck" rule while it was being written: it fired after 10 minutes
because the 15-minute window held only 10 minutes of data.

Failure classes decide routing: `INTERNAL` pages the platform team; `POLICY` and `VALIDATION`
belong to the person who made the request and should not page anyone.

## Service level objectives

Proposed, to be agreed with users before they are promised:

| Indicator | Target |
|---|---|
| API availability | 99.9% monthly |
| API read latency p95 | under 300 ms |
| `POST /deployments` p95 | under 500 ms |
| Deployments picked up within 30 seconds of the request | 95% (`outbox_oldest_due_age_seconds` is the indicator) |
| Audit write durability | 100% (written in the same transaction as the change) |

## Not built

- **OpenTelemetry tracing.** The seams exist: every request already has a correlation id and the
  outbox payload carries it to the worker, so adding a trace context next to it would link a
  worker's work to the request that caused it. This is the first thing to add.
- **Prometheus, Alertmanager, Grafana and a log store are not deployed** by this repository. The
  formats and rules are ready for them.
- **A worker `/metrics` endpoint** and a **worker heartbeat in readiness**. Queue age covers the
  failure that matters (work not being done).
- **Model health as a Prometheus metric** and notifications when a model turns critical.
