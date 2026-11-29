# Deploying to Kubernetes

`kubernetes/base` is a plain Kustomize base: readable YAML, no templating. It is the deployment
view of [architecture.md](../docs/architecture.md) as running objects, and it matches what the
Compose stack does on a laptop.

```mermaid
flowchart LR
    user["Users"] -->|"HTTPS"| ing["Ingress<br/>TLS"]
    ing --> web["web<br/>nginx, 2+ pods"]
    web -->|"/api, /health"| api["api<br/>2 to 10 pods, HPA"]
    api --> db[("PostgreSQL<br/>managed, external")]
    worker["worker<br/>2+ pods"] --> db
    mig["migrate Job<br/>before each release"] --> db
    api -.->|"OIDC keys"| idp["Identity provider<br/>external"]
    prom["Prometheus"] -.->|"/metrics"| api
```

| Object | What it is for |
|---|---|
| `Namespace` | `mlops`, with the `restricted` Pod Security level enforced |
| `ConfigMap mlops-config` | Non-secret settings. Production mode: needs an OIDC issuer, audience and keys URL |
| `Job mlops-migrate` | Schema migration, run before the new API and worker roll out |
| `Deployment api` + `Service` + `HPA` + `PDB` | Stateless API: 2 to 10 pods, scales on CPU, never fewer than 1 during a disruption |
| `Deployment worker` + `PDB` | Runs deployments and repairs stuck ones. Scale by adding replicas |
| `Deployment web` + `Service` + `PDB` | Static UI and the proxy to the API |
| `Ingress` | The only public entry point; TLS; routes everything to `web`. `/metrics` is not routed |
| `NetworkPolicy` | Default deny for incoming traffic; ingress to web, web and the metrics scraper to api |

Every pod runs as a non-root user, with a read-only root filesystem, all capabilities dropped,
the default seccomp profile and no service-account token.

## What you provide

1. **PostgreSQL 16.** A managed service is recommended: backups, failover and upgrades are then
   not this project's problem. Create a Secret named `mlops-database` with the key `DATABASE_URL`:

   ```bash
   kubectl -n mlops create secret generic mlops-database \
     --from-literal=DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST:5432/mlops?sslmode=require'
   ```

2. **An OIDC identity provider** (Keycloak, Entra ID, Okta, ...). Set `OIDC_ISSUER`, `OIDC_AUDIENCE`
   and `OIDC_JWKS_URL` in the ConfigMap, and make sure tokens carry the roles claim named in
   `OIDC_ROLES_CLAIM` with values such as `approver` and `release-manager`.

3. **Images** built by CI and pushed to your registry. Point the `images:` block in
   `kustomization.yaml` (or an overlay) at them, by digest for production.

4. **Ingress** class, host name and TLS certificate (`ingress.yaml`).

The application refuses to start with `APP_ENV=production` if any of these is missing or if the
development credentials are in use, so a half-configured release fails loudly instead of running.

## Releasing

```bash
kubectl -n mlops delete job mlops-migrate --ignore-not-found   # a Job's spec cannot be changed
kubectl apply -k deploy/kubernetes/base
kubectl -n mlops wait --for=condition=complete job/mlops-migrate --timeout=300s
kubectl -n mlops rollout status deploy/api deploy/worker deploy/web
```

The API's readiness probe checks that the database schema is at the revision the new image
expects, so new API pods do not receive traffic until the migration Job has finished, and the old
pods keep serving meanwhile (`maxUnavailable: 0`). Migrations are written to be backward
compatible, which is what makes that overlap safe. A pipeline that wants strict ordering can apply
the Job first and wait for it before applying the rest.

## Validating without a cluster

`make ops-validate` builds the base with Kustomize and checks every object against the Kubernetes
schemas (`kubeconform --strict`), and checks and unit-tests the Prometheus alert rules in
[`ops/`](../ops). CI runs it on every pull request.

## What is not here yet

- **Overlays** per environment (replica counts, resources, tighter egress). The base is meant to be
  patched, not edited.
- **A Helm chart.** Kustomize was chosen because the objects are few and fully visible; a chart
  is a packaging step if other teams need to install this with their own values.
- **Autoscaling the worker on queue age** (KEDA or a Prometheus adapter on
  `outbox_oldest_due_age_seconds`).
- **Egress policies** for the database and identity provider, whose addresses differ per environment.
- **This has not been applied to a live cluster.** The manifests are schema-valid and mirror the
  tested Compose stack, but readiness on a real cluster is unproven.
