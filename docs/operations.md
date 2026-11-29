# Operations guide

How to run, configure, scale, back up and troubleshoot the platform. For the design behind it see
[architecture.md](architecture.md); for what the monitoring status means see [monitoring.md](monitoring.md).

## Three ways to run it

| Command | Starts | Use it for |
|---|---|---|
| `make up` | PostgreSQL only | Working on the code: `make run`, `make worker`, `make ui` on your machine |
| `make stack-up` | Everything in containers | Demos, evaluation, the smoke test, CI |
| `make stack-down` | Stops the containers | Add `VOLUMES=1` to delete the database too |

After `make stack-up`, open http://localhost:8080 and run `make stack-seed` if you want the sample
data. `make smoke` runs the whole acceptance scenario against it in about ten seconds.

```mermaid
flowchart LR
    browser["Browser"] -->|"8080"| web["web<br/>nginx, static UI"]
    web -->|"/api, /health"| api["api<br/>FastAPI"]
    api --> db[("db<br/>PostgreSQL")]
    worker["worker<br/>deployments, reconciler"] --> db
    migrate["migrate<br/>runs once, exits"] --> db
    agent["Metrics agents<br/>service role"] -->|"POST /api/v1/metrics"| web
```

| Service | Image | Notes |
|---|---|---|
| `db` | `postgres:16.6-alpine` | Data lives in the `db-data` volume |
| `migrate` | backend image | `alembic upgrade head`, then exits. The API and worker wait for it to finish |
| `api` | backend image | Stateless. Health check calls `/health/ready` (database reachable, schema at the expected revision) |
| `worker` | backend image | Same image, command `python -m mlops.worker`. Runs deployments and repairs stuck ones |
| `web` | frontend image | nginx serves the UI and forwards `/api` and `/health`, so the browser sees one origin |
| `seed` | backend image | Optional (`make stack-seed`). Idempotent |

The backend is one image with different commands. Base images are pinned by tag and digest.

## Configuration

Every setting is an environment variable, validated at startup; a wrong value stops the process
instead of starting half configured. [`.env.example`](../.env.example) documents all of them and a
test keeps it in sync with the code. Copy it to `.env` (`make bootstrap` does this).

The full stack is a **demo setup**: it runs with `APP_ENV=local` so the persona sign-in works, and
it uses the development database password and token secret. The settings check refuses to start
with `APP_ENV=production` unless:

- `AUTH_BACKEND=oidc_jwt` with `OIDC_ISSUER`, `OIDC_AUDIENCE` and `OIDC_JWKS_URL` set, and
- the database URL does not contain the development credentials.

In that mode the development sign-in endpoint is not mounted at all. Behind a real identity
provider, people sign in there and paste or forward its token.

## Scaling

- **API:** stateless, so run as many replicas as needed behind a load balancer. Every request is
  one database transaction.
- **Worker:** `docker compose up -d --scale worker=3`. Workers claim events with row locks
  (`FOR UPDATE SKIP LOCKED`) and every state change is a compare-and-swap, so they cannot run the same
  deployment twice. This is tested with three workers racing on PostgreSQL.
- **Database:** one primary. Reads that matter are indexed; metric rollups and partitioning are a
  documented follow-up ([monitoring.md](monitoring.md)).

## Releases and upgrades

1. Build and tag the images (`make stack-up` builds them; CI does the same).
2. Start the new `migrate` container. It must finish before new API or worker containers start;
   compose enforces this. Write every migration to be backward compatible (add, do not rename or
   drop in the same release), so old API and worker containers keep working while the schema moves
   forward.
3. Roll the API replicas, then the workers. A worker that stops mid-deployment is handled by
   the reconciler (see below), and SIGTERM lets it finish its current event first.
4. Run `make smoke` against the new version.

To go back, run the previous image tags. Do not rely on downgrading the schema; if a migration must
be undone, restore from a backup taken before it.

## Backup and restore

```bash
make backup                                        # writes backups/mlops-<time>.dump (pg_dump, custom format)
make restore-check FILE=backups/mlops-<time>.dump  # proves it restores
```

`restore-check` loads the dump into a **scratch database next to the real one**, checks that models,
audit events, the schema revision and the append-only audit trigger came back, and drops the
scratch database. The live database is never touched. Run it on a schedule: a backup that has never
been restored is only a hope.

To restore for real after a disaster (the `pg_restore` step is exactly what `restore-check` exercises;
rehearse the drop and recreate on a copy before you need it):

```bash
docker compose stop api worker web
docker compose exec -T db sh -c 'dropdb -U "$POSTGRES_USER" "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
docker compose exec -T db sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner' < backups/mlops-<time>.dump
docker compose up -d --wait
```

Work done after the backup is lost, including deployment requests, so tell people which time you
restored to.

## Runbooks

**The UI says the API is unreachable.** `docker compose ps` and `docker compose logs api`. Then
`curl localhost:8080/health/ready`. A 503 names the failing check: `database` (cannot connect, check the
`db` container and `DATABASE_URL`) or `schema` (the migration did not run: `docker compose run --rm migrate`).

**A deployment stays `REQUESTED`.** The worker is not running or cannot reach the database:
`docker compose logs worker`. Start it. Waiting work is picked up by itself, and if the work note was
lost the reconciler writes a new one after `RECONCILE_STALE_SECONDS` (default 5 minutes).

**A deployment is stuck in `VALIDATING` or `DEPLOYING`.** The worker died mid-way. After
`RECONCILE_STALE_SECONDS` the reconciler fails that attempt as transient and, while attempts remain,
queues it again. The timeline shows "Recovered after a worker stopped". Nothing to do by hand.

**A deployment `FAILED`.** The failure class says what to do:

| Class | Meaning | Action |
|---|---|---|
| `TRANSIENT` | Timeout or unavailable runtime. Already retried automatically up to the limit | Fix the runtime, then Retry |
| `PERMANENT_RUNTIME` | The runtime refuses this model | Change the model or runtime; retrying will not help |
| `VALIDATION` | The artifact did not verify against its digest | Fix the artifact or register a corrected version |
| `POLICY` | A promotion rule refused it at execution time (for example archived since the request) | Check approval and stage |
| `INTERNAL` | A platform fault | Take the reference (correlation id) to the logs: `docker compose logs api worker \| grep <id>` |

**Events the worker gave up on.** After 10 failed deliveries an event is parked as `DEAD` and never
claimed again:

```sql
select id, payload, attempts from outbox_event where status = 'DEAD';
```

Find out why in the worker logs (`worker.event_failed`), fix the cause, then put it back with
`update outbox_event set status = 'PENDING', attempts = 0 where id = '<id>';`. This bypasses the
application, so note it in your incident log.

**Who changed what.** Every change is in the append-only audit table, readable in the UI (Audit tab,
approvers and admins) or with `GET /api/v1/audit-events`. The database refuses updates and deletes
on it.

## Security posture

Done:

- Containers run as non-root users, with read-only filesystems, no Linux capabilities and
  `no-new-privileges`.
- nginx sends a strict Content-Security-Policy (no inline scripts), `nosniff`, no framing and a
  same-origin referrer policy, and hides its version.
- Roles are checked before any data is read. Tokens are verified on every call.
- Dependencies are locked; CI runs `pip-audit`, `npm audit` and a secret scan; actions are pinned by commit.
- Base images are pinned by tag and digest.

Not done, and needed before a shared environment:

- **TLS.** The stack serves plain HTTP on 8080. Put it behind an ingress or load balancer that
  terminates TLS.
- **Secrets.** Provide the database password and any signing secret from a secret store, not `.env`.
- **Image scanning** of the built images in CI.
- **A `/metrics` endpoint, log shipping and alerts.** Logs are JSON with a correlation id on every line, which
  is the hook for all three.
- **Worker heartbeat** in `/health/ready`, and a rate limit at the gateway.
- Sign-in through a real identity provider has not been exercised (only the token verification is tested).
