# Inkbird production source reconciliation — 14 December 2026

The active production deployment at the time of inspection, `dpl_3fpj1BfWovPD5HWAUxGoMAzqZNVu`, matches the source of PR #51 (commit `1f48477aacf910f869621f869e055958fb712d7b`) exactly for the dashboard, API and Vercel configuration:

| Source | Deployed SHA-1 |
| --- | --- |
| index.html | 1ae7f75e208bde14656af3570bd65dfd82d09e15 |
| api/sensor.js | d243b5f5c16ea3f0f76d60d51d25e8a34901ac6a |
| vercel.json | 25944b31126eee1b962c678748b0df22f559b296 |

PR #52 added the CSV recovery workflow to main, which previously lacked these deployed failover changes. This reconciliation preserves the exact deployed failover implementation and incorporates only the recovery guidance section from #52. The API tests from #51 are retained; browser tests locate private CSV rows by name, independent of live feed ordering.

At 23:40 AEDT, the live office endpoint returned 65 measurements in the former outage (17:40–23:00, five-minute cadence). The independent archive endpoint did not yet contain the missing hours. These observations were reported restored from BLE, but timestamp alignment and integrity remain under physical validation. Do not claim exact timestamps or force a permanent archive refresh before validating the recovered batch. No readings are changed by this source reconciliation.

Before deployment, recheck the active alias and preserve all other source files by their existing content digests. Do not replace the production API with the earlier main version or use a stale deployment manifest.
