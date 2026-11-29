# Test Strategy

Principle: test behaviour at the cheapest level that can prove it. Business rules are proven without a database; concurrency and persistence are proven on a real PostgreSQL; the end-to-end scenario proves the system is wired together. Tests are deterministic: fixed clock, fixed ID generator, seeded data, no network access outside the test containers.

## What exists today

The pyramid below is the strategy. This table is the current state, with real counts, so the two can be
compared. Commands: `make check` (backend), `make ui-lint ui-test` (frontend), `make smoke`
(against a running stack), `make ops-validate` (manifests and alert rules).

| Level | Where | Count | Notes |
|---|---|---|---|
| Backend unit | `backend/tests/unit` | 523 | Lifecycle and deployment state machines, promotion policy, approval and separation of duties, rollback rules, failure classification and backoff, idempotency, outbox lifecycle, health thresholds and series maths, auth, error envelope, configuration. No database |
| Backend API | `backend/tests/api` | 180 | The real application over a migrated database with a fixed clock: validation, errors, RBAC, ETag, idempotency, **the real worker** running deployments, retries, rollbacks, crash recovery, duplicate delivery, lost work, monitoring, metrics, dev sign-in, contract drift |
| Backend integration | `backend/tests/integration` | 87 | Repositories and migrations on SQLite and PostgreSQL: constraints, compare-and-swap, outbox claiming with `SKIP LOCKED`, queries |
| Concurrency (PostgreSQL) | in the API and integration suites | 2 | Two sessions claiming at once never take the same event; three workers racing on nine deployments apply each exactly once. Run when `TEST_DATABASE_URL` is set (CI always sets it) |
| Architecture | `make arch` (import-linter) | 10 contracts | Domain purity, layer order, modules reach each other only through their application layer |
| Frontend unit and component | `frontend/src/**/*.spec.ts` (Vitest) | 82 | Chart maths, formatting, error normalisation, auth, interceptors, loader; screens in loading, empty, error and success states; actions shown or hidden by role |
| Frontend lint and format | ESLint with Angular and accessibility rules, Prettier | n/a | Part of CI |
| Alert rules | `ops/prometheus/alerts_test.yml` (`promtool`) | 6 | Which alerts fire for given series; caught a real fault in the "stuck deployment" rule |
| Smoke / acceptance | `scripts/smoke_test.py` against the Compose stack | 44 checks | Every persona, policy refusals, approvals, idempotent async deploy, production, monitoring, rollback, audit, security headers |
| Restore drill | `make restore-check` | 1 | A backup restores into a scratch database with the audit trigger intact |
| Manifests | `make ops-validate` (`kubeconform --strict`) | 16 objects | Kubernetes objects are schema-valid |

Backend coverage is gated at 85% in CI and is about 96%.

**Planned in the pyramid but not built** (and why): an adapter **contract suite** and a
**migration test on populated data** (each port has one adapter and there is one migration, so
there is nothing to compare yet); **browser end-to-end tests** (the smoke test covers the stack and
component tests cover the screens); a **load test**. See [known-limitations.md](known-limitations.md).

## Acceptance scenarios, and where each is proven

| # | Scenario | Proven by |
|---|---|---|
| 1 | Register a model and two versions | API tests; smoke test step 1 |
| 2 | Approve one version | API tests (approval and separation of duties); smoke step 3 |
| 3 | An unapproved version cannot be deployed | Domain policy tests; API tests (`NOT_APPROVED`, `PRIOR_ENVIRONMENT_NOT_SUCCEEDED`); smoke step 2; the worker repeats the check (`test_the_worker_repeats_the_policy_check_before_acting`) |
| 4 | Deploy an approved version asynchronously | API tests with the real worker; smoke step 4 |
| 5 | Monitoring data shown in the UI | Monitoring API tests; UI verified in a real browser against the stack. No automated browser test |
| 6 | Retry a failed deployment | Automatic: a flaky runtime succeeds on attempt 3. Manual: retry endpoint and the UI button tests |
| 7 | Roll back a production deployment, including unsafe rollback refusal | API tests (success; no previous; runtime incompatible; not the live deployment; another in flight); smoke step 7 |
| 8 | Duplicate deployment requests are safe | Idempotent replay (API and smoke); one in flight per model and environment (conflict); duplicate event delivery does not deploy twice; three concurrent workers |
| 9 | API failures are shown clearly in the UI | Component tests for error panels with the reference and retry (server error, unreachable, not found); interceptor tests (a 401 signs out) |
| 10 | Critical workflows verified by automated tests | Everything above runs in CI on every pull request |

## Test pyramid

| Level | Location | Runs on | What it proves |
|---|---|---|---|
| Unit | `backend/tests/unit` | in-memory | Lifecycle and deployment transition tables, approval and promotion policy, rollback rules, failure classification, metric status calculation, idempotency key hashing |
| Contract | `backend/tests/contract` | in-memory and real services | Every adapter honours its port: `ModelRuntime`, `TaskQueue`, `ArtifactStore`, `MetricsStore`, `IdentityProvider` |
| API | `backend/tests/api` | FastAPI test client, test database | Success, validation errors, missing records, conflicts, duplicates, authorization, error envelope, correlation ID |
| Integration | `backend/tests/integration` | PostgreSQL service container | Persistence, migrations, idempotency, concurrency, outbox claiming, retry, rollback, metrics queries |
| Resilience | `backend/tests/resilience` | PostgreSQL, simulated runtime | Crash after external success, crash before attempt commit, duplicate claim, runtime timeout, reconciler repair |
| Angular unit | `frontend/src/**/*.spec.ts` | Jest or Karma | Components, services, interceptors, loading, empty, success and error states, form validation, RxJS polling stops on terminal state |
| End-to-end | `frontend/e2e` and `scripts/smoke_test.py` | Docker Compose stack | The acceptance scenario below |
| Architecture | CI step | static | import-linter contracts (module boundaries, domain purity) |
| Migration | CI step | PostgreSQL | Forward migration on populated data; previous release's tests pass on the new schema (expand and contract) |

Test pyramid (bottom is cheapest and most numerous; top is most realistic and slowest):

```mermaid
flowchart BT
    unit["Unit tests<br/>state machines, policy, calculations<br/>no database, fastest, most numerous"]
    contract["Contract tests<br/>every adapter honours its port"]
    api["API tests<br/>FastAPI test client"]
    integ["Integration and migration tests<br/>PostgreSQL service container"]
    res["Resilience and concurrency tests<br/>real PostgreSQL, simulated runtime"]
    e2e["End-to-end and smoke<br/>few, slow, prove the stack is wired"]
    unit --> contract --> api --> integ --> res --> e2e
```

## Scenarios mapped to the assignment

| # | Acceptance scenario | Primary level |
|---|---|---|
| 1 | Register a model and two versions | API, integration |
| 2 | Approve one version (approver differs from registrant) | unit, API |
| 3 | Unapproved version blocked from Production | unit, API, resilience (worker re-check) |
| 4 | Deploy an approved version asynchronously (`202`, then `SUCCEEDED`) | integration, E2E |
| 5 | Monitoring data visible in Angular | Angular unit, E2E |
| 6 | Retry a failed deployment | integration, unit |
| 7 | Roll back a Production deployment, including unsafe rollback refusal | integration, unit |
| 8 | Duplicate deployment requests are safe | integration (parallel requests) |
| 9 | API failures are shown clearly in the UI | Angular unit, E2E |
| 10 | Critical workflows covered by automation | whole suite in CI |

## End-to-end scenario

Register model, register version, approve, deploy to staging, deploy to production, view metrics, roll back. Run against the Compose stack by `scripts/smoke_test.py` after every build, and by the E2E test where time allows.

```mermaid
flowchart LR
    s1["Register model"] --> s2["Register version"] --> s3["Approve"] --> s4["Deploy to staging"]
    s4 --> s5["Deploy to production"] --> s6["View metrics"] --> s7["Roll back"]
```

## Concurrency and resilience tests (G12 focus)

- Two parallel promotions for the same model and environment: exactly one succeeds, the other gets `409`.
- Same `Idempotency-Key` sent in parallel: one deployment, identical responses.
- Same key with a different body: `422`.
- Two rollbacks at once: one wins, the other gets `409 UNSAFE_ROLLBACK` or `STALE_VERSION`.
- Worker killed after the runtime call but before the result commit: the reconciler converges to the true state.
- Worker killed before the attempt commit: the lease expires and another worker retries.
- Runtime timeouts: classified `TRANSIENT`, retried with backoff, visible in the timeline.
- Outbox rows are not processed twice concurrently (`SKIP LOCKED`).

Crash-recovery test, step by step:

```mermaid
flowchart TD
    crash["Worker dies after the runtime deployed,<br/>before saving the result"] --> stuck["Attempt row still says DEPLOYING<br/>(intent was committed first)"]
    stuck --> scan["Reconciler scan:<br/>attempts in DEPLOYING longer than the timeout"]
    scan --> ask["Ask the runtime:<br/>status(deployment_id)"]
    ask --> live{"Model actually live?"}
    live -->|"yes"| ok["Commit SUCCEEDED, binding, audit<br/>(compare-and-swap)"]
    live -->|"no"| undo["Commit FAILED, undeploy if needed, audit"]
    ok --> done(["Database matches reality"])
    undo --> done
```

## Isolation from live systems

- The default `ModelRuntime`, `ArtifactStore` and `IdentityProvider` in tests are in-process fakes or the simulated adapter. No test calls a real cloud service.
- Clock and ID generator are injected, so time-dependent logic (timeouts, expiry, backoff) is tested without sleeping.
- Each integration test uses its own schema or transaction rollback; seed data is loaded from fixtures in `data/seed`.
- Frontend tests stub HTTP with the generated client's interfaces; the E2E test uses the Compose stack only.

```mermaid
flowchart LR
    t["Test"] --> app["Application under test"]
    app --> clk["Fixed clock and ID generator"]
    app --> rt["Simulated runtime<br/>failure injection"]
    app --> art["In-memory artifact store"]
    app --> idp["Fake identity provider<br/>test tokens"]
    app --> db[("Disposable PostgreSQL<br/>per test run")]
    live["Cloud services, real runtime, real IdP"] -.-|"never called in tests"| app
```

## Quality gates in CI

- Backend lint (ruff), types (mypy, strict for domain), tests with coverage threshold (target 85% overall, 95% for domain).
- Frontend lint, unit tests, production build.
- Contract tests, import-linter, OpenAPI diff, migration compatibility.
- Dependency audit (pip-audit, npm audit), secret scan (gitleaks), image scan (Trivy).
- Compose build and smoke test.

```mermaid
flowchart LR
    c["Commit"] --> g1["Lint and types"] --> g2["Tests and coverage gate"]
    g2 --> g3["Contract tests, import-linter,<br/>OpenAPI diff, migration check"]
    g3 --> g4["Dependency, secret and image scans"]
    g4 --> g5["Compose build and smoke test"] --> ok["Merge allowed"]
```

## Test data

`data/seed` holds the registry, deployment events and metrics from the assignment pack. The seed loader is idempotent. Models and versions that appear only in the metrics or events (for example `valve-health-model`) are created and marked `source=seed` so that foreign keys hold; this is documented in `data/README.md`.

## Coverage and limitations

- Coverage targets are gates, not goals; resilience and concurrency tests matter more than the percentage.
- Load testing is limited to a documented k6 baseline against the Compose stack; it does not prove production capacity.
- The simulated runtime proves the abstraction and failure handling, not integration with a real serving platform. Contract tests are the path to prove a real adapter.
- Visual and accessibility testing beyond automated checks requires manual review with assistive technologies.
