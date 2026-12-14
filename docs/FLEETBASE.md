# Fleetbase integration

[Fleetbase](https://github.com/fleetbase/fleetbase) is an open-source logistics platform
(dispatch, drivers, live tracking). This app decides **what to buy and from whom**; Fleetbase
**moves it**. The bridge connects the two over Fleetbase's public REST API and webhooks, so
arrival prediction and stock-out risk run on real deliveries instead of synthetic data.

The two run as separate programs. Fleetbase is AGPL-3.0; talking to it over its API keeps this
codebase independent of that license.

## What happens

```
PO placed ──> register shipment ──> POST /purchase-orders/{id}/fleetbase-order
                                        │  creates a Fleetbase order:
                                        │  pickup = supplier, dropoff = your warehouse,
                                        │  internal_id = PO number
                                        ▼
                              Fleetbase dispatches a driver
                                        │  signed webhooks
                                        ▼
               POST /integrations/fleetbase/webhook
```

| Fleetbase webhook | Effect here |
|---|---|
| `order.dispatched` | Shipment in transit, PO → IN_PROGRESS, `SHIPMENT_DISPATCHED` event (prediction re-runs) |
| `order.started` | Shipment in transit, PO → IN_PROGRESS |
| `order.completed` | Shipment arrived, PO → DELIVERED |
| `order.failed` | `TRANSIT_DELAY` event of 1 day |
| `order.canceled` | Recorded only; PO is left for a person to decide |
| any order event with a driver location | A location ping: progress, ETA, stall detection |

Each webhook is applied once even if Fleetbase retries it. Events for a PO that was already
closed by hand are recorded and skipped. `POST /purchase-orders/{id}/fleetbase-sync` pulls the
current state on demand, for when webhooks cannot reach this app.

## Setup

1. **Run Fleetbase** (Docker). Its API defaults to port 8000, which this app also uses, so
   move Fleetbase's API to 8100: in the Fleetbase folder's `docker-compose.override.yml` set
   the `httpd` service's ports to `!override ["8100:80"]`, set `"API_HOST": "http://localhost:8100"`
   in `console/fleetbase.config.json`, then `docker compose up -d`.
2. **Create an API key** in the Fleetbase console (http://localhost:4200) under
   **Developers → API Keys**. Use the key that starts with `flb_live_` (or `flb_test_`):
   Fleetbase's REST API takes that key as the bearer token. The `$2y$...` "secret key" is
   only accepted from Fleetbase's own Node SDK.
3. **Add a webhook** under **Developers → Webhooks** pointing at
   `http://<this-app-host>:8000/api/v1/integrations/fleetbase/webhook` with the `order.*`
   events, and copy its signing secret. From inside Fleetbase's Docker network, this app on
   your machine is `http://host.docker.internal:8000` (Linux: add
   `extra_hosts: ["host.docker.internal:host-gateway"]` to the `queue` service).
4. **Configure this app** in `backend/.env`:

   ```
   FLEETBASE_API_URL=http://localhost:8100
   FLEETBASE_API_KEY=<flb_live_... key>
   FLEETBASE_WEBHOOK_SECRET=<webhook signing secret>
   ```

   `GET /api/v1/integrations/fleetbase/status` confirms it is configured.

## Security

- Webhooks are accepted only with a valid `X-Fleetbase-Signature`
  (`t=<unix>,v1=<HMAC-SHA256 of "t.body">`), no older than five minutes. With no
  `FLEETBASE_WEBHOOK_SECRET` set, the endpoint refuses everything.
- Keys stay in `backend/.env` (git-ignored) and are never returned by the API.
