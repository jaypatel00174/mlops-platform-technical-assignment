# Demo walkthrough

A 15-minute tour that uses every person and every action. It runs on the container stack, so it
needs only Docker and make.

```bash
make stack-up        # builds and starts everything
make stack-seed      # optional: sample data (it is dated July 2026, so it reads "Stale" until fresh metrics arrive)
```

Open http://localhost:8080. Switch person from the menu at the top right, then Sign out. The model
in this tour is new ("Churn Predictor"), so the demo starts clean.

| Person | Role | Can | Cannot |
|---|---|---|---|
| Alice | ML engineer | Register models and versions, validate, deploy to dev and staging, retry and roll back there | Approve, deploy to production, read the audit trail |
| Bob | Approver | Approve and reject, read the audit trail | Deploy, register |
| Carol | Release manager | Deploy anywhere, roll back, archive | Register, validate, approve |
| Vera | Viewer | Read everything | Any action |
| Admin | Admin | Everything | Approve what they registered themselves |

## Act 1. Alice registers and validates

1. Models, then **Register model**. Type the name `Churn Predictor`; the id fills itself in. Framework `xgboost`, owner `Growth Team`.
2. On the model page click **Register version**, then **Fill with sample values**. Use `1.0.0`. Register a second version, `2.0.0`.
3. In the Versions tab, open the `…` menu on each version and choose **Validate**. Stage becomes Validated; approval stays "Pending review".
4. Notice what Alice cannot do: there is no Approve action, and in the Deploy dialog Production is greyed out.

## Act 2. Bob decides

1. Open Churn Predictor, then `…` on `2.0.0`, then **Approve…** with a comment. It becomes Approved.
2. On `1.0.0` choose **Reject…** and give a reason. It is Rejected for good and can never be deployed.
3. Open the **Audit** tab. Every step is there with who did it, for example "stage VALIDATED → APPROVED". Alice and Carol see "for approvers and admins" instead.

## Act 3. Alice deploys, and things go wrong on purpose

1. Alice: `…` on `2.0.0`, **Deploy…**, **Staging**. You land on the deployment page and watch the stepper go Requested, Validating, Deploying, Succeeded. The version's stage becomes Staging.
2. Failure paths use markers on the artifact URI. Register new versions, edit the **Artifact URI**, validate, have Bob approve, then deploy to staging:

| Add to the artifact URI | What happens |
|---|---|
| `?sim=flaky:2` | Two timeouts, retried automatically with backoff, then success on attempt 3 ("Retry scheduled automatically" in the timeline) |
| `?sim=timeout` | Three attempts, then stops: `FAILED`, class `TRANSIENT` |
| `?sim=reject` | The runtime refuses it: `FAILED`, class `PERMANENT_RUNTIME`, no automatic retry |
| `?sim=missing` | The artifact check fails before anything is deployed: class `VALIDATION` |

3. On a failed deployment click **Retry** to show the person-driven path.

## Act 4. Carol promotes to production and rolls back

1. Show the safety rule first: Carol deploys a version that never reached staging to Production. The dialog shows the refusal inline: it must succeed in staging first.
2. Carol deploys `2.0.0` (already in staging) to **Production**. It succeeds, the stage becomes Production, and the Overview's "Live in production" goes up.
3. For a rollback there must be two successes in the same environment: deploy another approved version through staging and then to production.
4. Deployments page, open that production deployment, **Roll back**. A ROLLBACK deployment of the previous version runs; the original shows "Rolled back".
5. Try **Roll back** on the very first deployment in an environment: it is refused, and the message says why (nothing to go back to).
6. **Archive** a version that is not live. Archiving a live version is refused, and the menu hides the action.

## Act 5. Vera and Admin

- Vera can open everything (overview, charts, deployments, timelines) and has no action buttons at all.
- Admin has every action. Register a version as Admin, validate it, then try to **Approve** it: refused with a separation-of-duties error. The toast offers **Copy ref**, the correlation id that finds the request in the logs.

## Act 6. Monitoring with fresh data

Metrics come from machines, not people, so send them from a terminal:

```bash
BASE=http://localhost:8080/api/v1
TOKEN=$(curl -s -X POST $BASE/dev/token -H 'Content-Type: application/json' \
  -d '{"subject":"agent","roles":["service"]}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["access_token"])')
send() {  # usage: send <version> <environment> <error_rate>
  curl -s -X POST $BASE/metrics -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
    -d '{"samples":[{"model_id":"churn-predictor","version":"'$1'","environment":"'$2'","ts":"'$(date -u +%Y-%m-%dT%H:%M:%SZ)'","latency_ms":95,"throughput_rpm":1200,"error_rate":'$3',"quality_score":0.9,"drift_score":0.1,"availability":99.8}]}'; echo; }
send 2.0.0 production 0.004       # healthy
```

1. Model page, **Monitoring**, version `2.0.0` in production: **Healthy**, with the last sample time.
2. `send 2.0.0 production 0.08` a few seconds later: **Critical**, with the reason "error_rate averaged … critical limit of 0.05". On the chart the point crosses the red dashed limit line. Hover a chart, or focus it and use the arrow keys.
3. Send a sample for another version and open **Compare**: metric changes from one version to the other, green when better.
4. **Overview**: the fleet-health ring changes. Click a segment to filter the model list.
5. Send the same batch twice: the response says `"duplicates"`. Resending is safe.

## Act 7. Platform behaviour worth showing

- **Duplicate and conflicting requests.** Stop the worker (`docker compose stop worker`), deploy to dev, deploy the same version again: the second request is refused as "already in progress" and names the first. Start the worker (`docker compose start worker`) and it completes.
- **Crash recovery.** Kill the worker while something is mid-flight, restart it, and wait about five minutes: the timeline shows "Recovered after a worker stopped" and the deployment finishes.
- **Errors in the UI.** `docker compose stop api`: a banner appears ("The platform API is not answering") and pages show "Cannot reach the server" with Try again.
- **Dark mode.** The sun and moon icon cycles System, Light and Dark.
- **Operator view.** `docker compose exec api python -c "import urllib.request;print(urllib.request.urlopen('http://127.0.0.1:8000/metrics').read().decode())"` shows deployments by status and the age of the oldest waiting work; the web tier does not expose it.

## Reset

`make stack-down VOLUMES=1` deletes everything, including the database.
