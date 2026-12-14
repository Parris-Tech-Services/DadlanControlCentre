# Office observation service

`dadlan-office-ingest` is an ES module Worker with a single persistent D1 binding. It does not use GitHub, fetch web feeds, dispatch workflows or share credentials with the bedroom watchdog.

## Deployment and rotation

1. Use a dedicated D1 database in APAC named `dadlan-office-observations` and apply `schema.sql` once before deploying. Reapplying this initial schema preserves measurements. Back up the database before changes to the schema.
2. Bind that database as `DB` and add plain-text bindings `IMAC_PUBLIC` and, when provisioned, `THINKPAD_PUBLIC`. Each is a distinct Ed25519 public key in base64 SPKI DER. No private key goes to Cloudflare. Omit an unprovisioned device's binding. A missing binding disables writes for that identity. Generate a replacement on that device and replace only its public binding to rotate. Verify after deployment with a genuine observation and compare receipt counts.
3. Deploy `worker.mjs` as the main module using the Cloudflare Workers Scripts API, compatibility date 2026-12-14 UTC. Preserve the database binding and both provisioned public bindings on updates. Set Workers observability sampling to 0.05 with traces at 0.01. Enable the workers.dev subdomain and disable preview URLs. Schedule `*/15 * * * *` to check freshness independently of Vercel. Failed checks are Worker errors, not outbound messages. Missing provisioned collectors produce warnings. Check /health.json from a separate monitor for endpoint outages.
4. Run `node --test worker.test.mjs` with Node 24. The tests use an in-memory SQLite database and generated test keys. Never run synthetic writes against production.

## Signed ingestion

POST only to `https://dadlan-office-ingest.parris-neathaustralia.workers.dev/v1/observations`. Content type application/json. Include X-Inkbird-Collector (imac or thinkpad), X-Inkbird-Time (Unix seconds, within 300 seconds), X-Inkbird-Nonce (32 lowercase random hex characters) and X-Inkbird-Signature (standard base64 of the Ed25519 signature over the first three header values separated by LF, one more LF and the exact body bytes). Never follow redirects when submitting.

Send an object with sensor equal to office and readings containing 1–40 objects, up to 16 KiB total. Each has integer ts in Unix seconds since 1 December 2026 UTC or later, at most 120 seconds ahead of server time, temp in Celsius from −40 to 80, humidity in percent, optional nullable battery in percent, and source equal to live. Exclude inferred and unverified historical observations. An HTTP 200 confirms the whole batch. A 409 indicates replay or a conflicting immutable observation. Use a fresh nonce on retries, even after timeouts. Pause repeated authorization failures. A conflict with a fresh nonce requires reviewing the local rows. Never overwrite or discard a conflicting row.

## Data and cost boundaries

D1 stores observations indefinitely indexed by collector and original timestamp. Both devices may observe the same instant. Atomic batches update hourly statistics only for new rows. Historical replay updates the upload time separately from the latest observation time. Replay nonces expire after 660 seconds, longer than the entire signed acceptance window.

GET /health.json returns a freshness flag and latest timestamps. /feed.json, /latest.json and /history.json share a 60-second cache and return readings from the last day (up to 2880) and 30 days of hourly aggregates. All routes are public by design. No signatures, nonces, keys or configuration records are returned. Hourly output prefers the iMac if both reported in one hour. Raw data from both persists, and missing hours are omitted. The public API is a bounded window, not a bulk export. Use authenticated D1 access for older history. A stale status applies after 15 minutes without an observation.

At two devices sampling every two minutes, plan for 1440 rows per day plus indexes and aggregates. Verify [D1 quotas](https://developers.cloudflare.com/d1/platform/pricing/) and [Workers quotas](https://developers.cloudflare.com/workers/platform/pricing/) account-wide before large replays. Public traffic and cache misses across regions consume shared quota. No subscription change is required. Check database growth well before the free 500 MB database cap.
