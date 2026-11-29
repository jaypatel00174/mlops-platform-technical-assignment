# MLOps Platform

**Role level: G12 (Principal Software Engineer / Technical Lead)**

A control plane for machine-learning models: register and version models, approve and promote
them, deploy asynchronously and safely, monitor how they behave, and roll back. The focus is
production-quality engineering, not model training.

![Overview](docs/screenshots/02-overview.png)

## Problem statement

An industrial organization runs many ML models across plants and environments. The platform must
govern how a model version gets into production (approval, promotion rules, audit), make
deployments safe (asynchronous, idempotent, reversible), and show whether deployed models are
healthy. The assignment brief, the G12 expectations and the evaluation scorecard are in
[`MLOps_G12_G13_Technical_Assignment_Pack/`](MLOps_G12_G13_Technical_Assignment_Pack/).

## Architecture in brief

- **Modular monolith** with four modules (registry, governance, deployment, monitoring): one codebase,
  one image, two entry points (`api`, `worker`). Module boundaries are enforced by import-linter in CI.
- **Ports and adapters**: the model runtime, queue, artifact store, metrics store and identity
  provider are interfaces, and configuration selects the adapter, so nothing is tied to a cloud or vendor.
- **PostgreSQL** is the system of record and also the work queue (transactional outbox). The database
  enforces the important rules: one in-flight deployment per model and environment, optimistic
  locking, idempotency keys, append-only audit.
- **Asynchronous deployment.** `POST /deployments` records the request, an outbox event and an audit
  entry in one transaction and answers `202`. A worker validates, deploys, retries transient
  failures with backoff and records every attempt. A reconciler repairs work a crash left half done.
- **Governance**: approval with separation of duties, promotion rules (production needs approval and a
  successful staging deployment), role-based access, rollback safety checks, full audit history.
- **Angular** UI talks only to the versioned REST API through a client typed from the published OpenAPI contract.

![Logical architecture](docs/architecture-diagram.png)

Detail: [architecture](docs/architecture.md) (with the Kubernetes deployment view, scaling, trade-offs and
rejected alternatives), [ADRs](docs/adr/), [API design](docs/api-design.md),
[answers to the ten G12 questions](docs/questions.md), [leadership artifacts](docs/leadership/)
(delivery plan, risk register, roadmap, code-review and production-readiness checklists).

## Technology stack

| Area | Choices |
|---|---|
| Backend | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PostgreSQL 16 (SQLite for fast tests), structlog, prometheus-client |
| Frontend | Angular 22 (standalone, signals, zoneless), Angular Material, RxJS, TypeScript strict, Vitest, ESLint |
| Quality | pytest, ruff, mypy strict, import-linter, ESLint with accessibility rules, Prettier, `promtool`, `kubeconform` |
| Packaging and delivery | Docker (multi-stage, non-root, pinned by digest), Docker Compose, nginx, Kustomize, GitHub Actions |

## Run it

### Everything in containers (needs only Docker and make)

```bash
make stack-up      # builds the images and starts database, migrations, API, worker and web UI
make stack-seed    # optional: sample models, versions, deployments and metrics
make smoke         # optional: runs the whole acceptance scenario against it (about 10 seconds)
```

Open **http://localhost:8080** and pick a person to sign in. `make stack-down` stops it
(`VOLUMES=1` also deletes the database). `docker compose up --build` works too.

This is a demo setup (development credentials, persona sign-in). For configuration, scaling, backup
and restore, runbooks and what a shared environment still needs, see [docs/operations.md](docs/operations.md).

### For working on the code

Requirements: [uv](https://docs.astral.sh/uv/), Docker, make, Node 24.

```bash
make bootstrap     # creates .env from .env.example, installs Python 3.12 dependencies
make up            # starts PostgreSQL only
make migrate       # applies database migrations
make seed          # loads the sample data from data/seed (idempotent)
make run           # API on http://localhost:8000 (Swagger UI at /docs)
make worker        # second terminal: runs the deployments the API accepts
make ui-install    # once: installs the Angular dependencies
make ui            # third terminal: the web UI on http://localhost:4200
```

The API only records a deployment request and answers `202`; without `make worker` a deployment
stays `REQUESTED`. You can start several workers; they share the queue safely.

## Tests and quality checks

```bash
make check         # backend: ruff, strict mypy, architecture rules, tests with an 85% coverage gate
make ui-lint       # frontend: ESLint (incl. accessibility rules) and Prettier
make ui-test       # frontend: unit and component tests
make smoke         # acceptance scenario against the running stack (44 checks)
make ops-validate  # Kubernetes manifests (kubeconform) and Prometheus alert rules (promtool)
TEST_DATABASE_URL=postgresql+psycopg://mlops:mlops@localhost:5432/mlops make test   # adds the PostgreSQL concurrency tests
```

About 790 backend tests (96% coverage), 86 frontend tests, 44 smoke checks, all in CI on every pull
request. [Test strategy](docs/test-strategy.md) maps each of the ten acceptance scenarios to the tests that prove it.

## API documentation

- **Interactive:** Swagger UI at http://localhost:8000/docs while `make run` is running; ReDoc at `/redoc`.
- **Contract:** [`docs/openapi.json`](docs/openapi.json), exported from the code. A test fails if it drifts, and the
  UI's TypeScript types are generated from it (`make openapi`).
- **Design and behaviour:** [docs/api-design.md](docs/api-design.md): resources, status codes, error envelope, idempotency, pagination.

Every error is `application/problem+json` with a stable `code` and a `correlation_id`. Operator
endpoints: `GET /health`, `/health/live`, `/health/ready`, and Prometheus `/metrics` (internal only).

## Screenshots

| | |
|---|---|
| ![Models](docs/screenshots/03-models.png) **Model inventory:** search, filters, health at a glance | ![Versions](docs/screenshots/04-versions.png) **Versions:** stage, approval, where each is live |
| ![Monitoring](docs/screenshots/05-monitoring.png) **Monitoring:** six metrics with the health limits drawn on them | ![Compare](docs/screenshots/06-compare.png) **Version comparison:** metric changes, green when better |
| ![Failed deployment](docs/screenshots/07-deployment-failed.png) **Deployment detail:** progress, failure class explained, attempts, timeline, retry | ![Critical model](docs/screenshots/08-critical.png) **A critical model** with the reasons |
| ![Dark](docs/screenshots/09-overview-dark.png) **Dark mode** | ![Mobile](docs/screenshots/10-mobile.png) **Responsive layout** |

## Sample workflows

**Tour with every person and every action (15 minutes):** [docs/demo-walkthrough.md](docs/demo-walkthrough.md).

**The core flow from a terminal** (against the container stack; tokens come from the development sign-in):

```bash
B=http://localhost:8080/api/v1
tok() { curl -s -X POST $B/dev/token -H 'Content-Type: application/json' -d "{\"subject\":\"$1\",\"roles\":[\"$2\"]}" | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])'; }
ALICE=$(tok alice ml-engineer); BOB=$(tok bob approver); CAROL=$(tok carol release-manager)
post() { curl -s -X POST "$B$1" -H "Authorization: Bearer $2" -H 'Content-Type: application/json' ${4:+-H "Idempotency-Key: $4"} -d "${3:-{\}}"; echo; }

post /models $ALICE '{"id":"demo","name":"Demo","owner":"me","framework":"sklearn"}'
post /models/demo/versions $ALICE '{"version":"1.0.0","algorithm":"gb","artifact_uri":"s3://m/demo/1","artifact_digest":"sha256:'$(printf 'a%.0s' {1..64})'","training_data_ref":"s3://d/x"}'
post /models/demo/versions/1.0.0/validate $ALICE
post /models/demo/versions/1.0.0/approve $BOB '{"comment":"ok"}'
post /deployments $ALICE '{"model_id":"demo","version":"1.0.0","environment":"staging"}' key-12345678   # 202, then SUCCEEDED
post /deployments $CAROL '{"model_id":"demo","version":"1.0.0","environment":"production"}' key-87654321
```

Three behaviours worth trying: deploy an unapproved version (refused with a policy reason), send the
same deploy twice with the same `Idempotency-Key` (replayed, never duplicated), and register a version
whose artifact URI ends in `?sim=flaky:2` (fails twice, retries on its own, then succeeds).

## Repository layout

```text
backend/    Python application (src/mlops: kernel, platform, registry, governance, deployment, monitoring), tests, migrations
frontend/   Angular application, nginx config and Dockerfile
data/       seed data and notes on its inconsistencies
docs/       architecture, API design, ADRs, test strategy, operations, observability, limitations, leadership artifacts
deploy/     Kubernetes manifests (Kustomize), schema-validated
ops/        Prometheus alert rules with unit tests
scripts/    smoke test, restore drill, manifest validation
.github/    CI: backend, frontend, deployment files, Compose stack with smoke test, security
```

## Project status

All milestones are implemented and merged through pull requests with CI green.

| Milestone | Scope |
|---|---|
| Design baseline | Architecture, ADRs, API design, leadership artifacts |
| M0 Foundations | Tooling, configuration, CI, architecture rules |
| M1 Domain and persistence | State machines, policy, persistence, migrations, seed loader |
| M2 Registry and governance API | Models, versions, approvals, error envelope, RBAC |
| M3 Asynchronous deployments | Outbox, worker, idempotency, retry, rollback, reconciler |
| M4a Monitoring API | Metric ingest, series, health status, version comparison |
| M4b Angular UI | Overview, models, versions, deployments, monitoring, error states |
| M5 Packaging and CI | Container images, Compose stack, smoke test, backup and restore drill |
| Final review | Metrics endpoint, Kubernetes manifests, alert rules, lint, component tests, documentation |

## Known limitations

The full, honest list is in [docs/known-limitations.md](docs/known-limitations.md). The ones that matter most:

- **The model runtime is simulated.** Deployments, retries, failure classes and rollback are real; no model is actually served.
- **Real identity provider sign-in is untested.** Token verification is tested with generated keys; the UI uses a development sign-in locally.
- **Multi-tenancy is partial:** `tenant_id` is stored and filtered, but model ids are globally unique and there is no row-level security.
- **No browser end-to-end tests, no load test, and no OpenTelemetry tracing.** The Kubernetes manifests are schema-valid but have not been applied to a live cluster.
- The stack serves plain HTTP with development credentials; TLS and secrets belong to the environment.

## Future improvements

Near-term and later work, with the trigger for each, is in the [roadmap](docs/leadership/roadmap.md). In
priority order: OpenTelemetry tracing, a real runtime adapter, tenant isolation in the database
(composite keys, row-level security), metric rollups and partitions, per-model health thresholds with
notifications, browser end-to-end tests, and worker autoscaling on queue age.

## Branching

Feature branches merge into `dev` by pull request; `dev` is promoted to `main` by a release pull
request. See [branching and release flow](docs/leadership/branching-and-release-flow.md).
