# Known limitations

What this submission does not do, or does only partly, and what that means in practice. Items are
grouped by area; each says what would change it. Nothing here is hidden elsewhere: if a behaviour
is not listed, it is either implemented and tested or not claimed.

Where a limitation is a deliberate scope decision, the reasoning is in
[architecture.md](architecture.md) (non-goals, trade-offs) and the [roadmap](leadership/roadmap.md)
says when it would be revisited.

## Scope decisions

| Limitation | Effect | What would change it |
|---|---|---|
| **The model runtime is simulated** (`SimulatedRuntime`). Nothing is really served | Deployments, retries, failure classes and rollback are real; the model never answers a prediction. Failures are chosen with `?sim=...` on the artifact URI | A new adapter for the `ModelRuntime` port (Kubernetes, a serving gateway, SageMaker). No other code changes |
| **Artifact reachability** is checked at deploy time, not by `validate` | A version can be validated with an unreachable artifact and fail later as `VALIDATION` | Call the same verification from the validate use case |
| **Training, feature stores and a real artifact store** are out of scope | Artifact URIs and digests are recorded and verified through the runtime port only | An `ArtifactStore` adapter |
| **Seed data** is imported as given, including its inconsistencies | Stage and approval are not re-derived. See `data/README.md` | n/a |

## Multi-tenancy

- `tenant_id` is stored on every row and every repository read is filtered by it, but **model ids
  are globally unique** and there are no composite tenant keys or row-level security. Two tenants
  cannot both own a model called `fraud-detector`. Isolation relies on the application, not the database.
- The reconciler runs for the **default tenant only**. Workers claim events across tenants.
- *Change:* composite keys and PostgreSQL row-level security, then reconcile every tenant.

## Concurrency and idempotency

- `Idempotency-Key` is supported on `POST /deployments` only. Retry and rollback are guarded by state
  checks (only a `FAILED` deployment retries; one deployment in flight per model and environment).
- Two *simultaneous* requests with the same key are resolved by a database constraint: one wins and
  the other gets `409`. A repeat that arrives after the first finishes is replayed. The race is
  reasoned about but not covered by a test.
- Optimistic concurrency (`ETag` and `If-Match`) is implemented in the API for version actions, but
  **the UI does not send `If-Match`**. A person acting on a stale screen can overwrite a newer
  decision; the server's own rules (stage, approval, separation of duties) still hold.
- A manual retry beyond the automatic attempt budget is not retried automatically again.

## Security

- **Identity.** Token verification (signature, issuer, audience, expiry, roles claim) is tested with
  generated keys. Sign-in through a **real identity provider has not been exercised**. The
  persona sign-in is a development endpoint, mounted only for `dev_jwt` in `local` or `test`.
- The UI keeps the token in `sessionStorage`. A strict Content-Security-Policy (no inline scripts)
  limits what could read it, but a token-in-memory flow with refresh would be stronger.
- **The audit table is append-only through a database trigger**, but the application's database role
  is not restricted to insert-only privileges. A privileged operator can still change history.
- **TLS, secrets management and a gateway rate limit** are expected from the environment and are
  not provided. The Compose stack serves plain HTTP with development credentials.
- Container images are pinned and run hardened (non-root, read-only, no capabilities), but they are
  **not scanned for vulnerabilities** in CI.
- RBAC is a fixed role-to-action table. There is no per-model or per-team ownership.

## Monitoring

- Health status is computed **when asked**, from one default set of thresholds. There is no status
  history, no per-model thresholds, and no alert is raised by the platform itself.
- Metric series are aggregated in application code from raw rows, refused above 100,000 samples in a
  range. There are no rollup tables or time partitions yet (a PostgreSQL-only migration, designed
  in [architecture.md](architecture.md) section 11).
- "Last successful inference" is the time of the newest metric sample: the platform sees metrics,
  not individual predictions.
- Drift and quality are values the agent reports; the platform does not compute them.

## Observability and operations

- Logs (structured JSON with correlation IDs), `/metrics`, health and readiness, and failure
  classification are implemented. **OpenTelemetry tracing is not.**
- Alert rules and a dashboard proposal are provided and the rules are unit-tested with `promtool`,
  but **no Prometheus, Alertmanager or Grafana is deployed** by this repository.
- Only the API exposes `/metrics`. Worker activity is visible through database-backed gauges
  (deployments by status, queue age), not through a worker endpoint.
- `/health/ready` does not include a worker heartbeat. A dead worker is detected by the queue-age
  alert, not by readiness.
- Kubernetes manifests (Kustomize) are schema-validated and mirror the tested Compose stack, but
  **have not been applied to a live cluster**. There are no environment overlays and no Helm chart.
- The disaster-restore procedure's `pg_restore` step is exercised by `make restore-check`; the
  drop-and-recreate step is not rehearsed.

## Scale

- Designed for the load stated in architecture.md section 11, **not load-tested**. There is no
  benchmark or soak test.
- The database is the queue (transactional outbox). That is deliberate at this volume; the
  [ADR](adr/ADR-002-async-deployment-with-transactional-outbox.md) names the threshold for moving to a broker.
- The Overview screen asks for each model's health separately (one request per model). That is fine
  for dozens of models and would need a fleet-level endpoint for thousands.
- Lists are capped (200 deployments per request, cursor pagination for models); there is no server-side
  pagination for deployments.

## Frontend

- Unit and component tests cover logic, interceptors, error and empty states and role-based actions
  (82 tests). There are **no browser end-to-end tests** and **no formal accessibility audit**; the UI was
  checked by hand in a real browser (light, dark and mobile) and linted with Angular's accessibility rules.
- Live updates are polling, paused when the tab is hidden. Server push is a later option behind the
  same API.
- English only; no internationalisation. No offline support.

## Testing

- No separate **adapter contract test suite**: each port has one adapter today, so there is nothing
  to compare. Add it with the second adapter.
- No **migration test on populated data**: there is a single migration. Add one with the second.
- PostgreSQL-specific behaviour (row locking, concurrent workers, the append-only trigger) is tested
  only when `TEST_DATABASE_URL` is set. CI always sets it; a plain local `make test` skips two tests.
