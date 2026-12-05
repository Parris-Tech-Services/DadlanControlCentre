# Inkbird — canonical numbered outstanding backlog

Audit date: 4 December 2026 (Australia/Sydney). **55 stable task IDs (see checkbox status).** Owner: DadLAN Control Centre for Inkbird; JoshHub for storm/UI; JoshHealth for private health; existing AntiSlop/AutoPatch/ForgeGrid for quality, updates and operations. This is the consolidated work queue, not another dashboard or deployment.

Status meanings: TODO = implementation or remediation; VERIFY = implemented/configured but missing acceptance evidence; BLOCKED = dependency or permissions; OPTIONAL = conditional on owner choice. Priority is an audit decision, not a new spending or hardware authorisation. Keep numbers stable; mark completed items with evidence/commit rather than renumbering. Do not count fixture success as physical-device proof. No purchase, private data publication, credential changes, physical shutdown or new paid service is authorised by this list.


## 5 December follow-up — release packaging and archive scheduler

- PR #23 merged as 2be51f148009efb9de4d5d58cf11f6a9dc8d4c90. Fresh Mac archive and installer now ship runtime/recovery modules and updater scripts. Packaged self-test runs before publishing. Hosted Linux/Intel Mac checks, consolidation and Pages deployment succeeded. Real owner-device installation is still unverified.
- PR #24 merged as 17611353a3d400ebc0ec7037f2e6fafd63956341. Replace long-running/self-dispatching mirror with bounded hourly runs and a refresh on relevant main changes. Six local synthetic shell cases passed, including transport, mirror and push failures. Public mirror run 47457233031 pending at follow-up; the data branch still lacked recovery fields. Task #55 remains partial. The cadence change affects archive refresh, not device sampling.
- PR #25 proposes shipping acceptance diagnostics and a manifest regression test in the pinned Mac updater. Do not mark #18 or #19 complete until actual approved device release and acceptance evidence exist.
- Read-only private warehouse check confirmed continuing genuine observation timestamps despite stale public archive. Keep private measurements out of this repository. Full-resolution and backup-aware ingestion still need acceptance.
- Existing private Mac recovery workflow was cancelled; no remote device access or physical acceptance established. Do not change live collector configuration, credentials or device power state without a verified owner-device path and appropriate approval.

## P0 — Recover storm readings and prove continuity

1. [ ] **BLOCKED: export** — Export the IBS-TH2 Plus history from the vendor app; retain the original privately, confirm time zone, units, cadence and active probe. *(Sources: R, U, T.)*
2. [ ] **PARTIAL / BLOCKED: export** — Existing normalization plus new private recovery_preview.py compare exact original timestamps against a read-only SQLite database, retaining conflicting measurements and source labels in a separate private CSV. Actual vendor export and reconciliation still required. No upload or live database write.
3. [ ] **BLOCKED: protocol evidence (research completed)** — Manufacturer community confirms history is stored on-device and Engbird retrieves it (https://community.inkbird.com/t/wifi-cloud-data-storage-question/726). Current inkbird-ble documentation covers passive readings; BirdMenu documents an unsupported offline-history layout and warns about undocumented protocol (https://github.com/rioriost/birdmenu). No verified IBS-TH2 Plus history write/read sequence established; use official CSV.
4. [x] **VERIFIED COMPLETE** — Read the combined data-branch archive: five source-labelled ThinkPad measurements within the primary gap (16:59:56, 17:05:05, 17:10:05, 17:15:05, 17:20:05 AEDT); longest received-observation interval 29m56s, not 56m. This does not replace the 27 original two-minute iMac slots or prove all local readings were uploaded. Evidence: data branch inkbird/latest.json, inspected 4 Dec.
5. [ ] **PARTIAL** — Actual archive contains five genuine ThinkPad observations during the 56-minute iMac gap on 4 Dec (#4). Controlled real-device failover with active transition, upload and source-labelled history acceptance remains outstanding. Native tray installation belongs to the separate owner acceptance list.
6. [ ] **VERIFY** — Prove physical failback after iMac recovery, including the two primary-fresh checks and no duplicate samples. *(Sources: H.)*
7. [ ] **VERIFY** — Test temporary internet loss and recovery: local SQLite buffer survives, queued observations upload idempotently and archive matches. *(Sources: H, R.)*
8. [ ] **VERIFY** — Test actual Bluetooth interruption and recovery on the ThinkPad, including radio restart and sensor-unreachable/recovered events. *(Sources: H, R.)*
9. [ ] **VERIFY** — Test low-battery warning, critical-battery halt, final upload/checkpoint and recovery on mains or sufficient charge; avoid intentionally damaging battery health. *(Sources: H, R.)*
10. [ ] **VERIFY** — Test real Windows reboot and subsequent user logon: task starts, BLE capture resumes, queue and installed version survive. *(Sources: H, R.)*
11. [ ] **BLOCKED: device access** — Investigate unattended before-logon Windows collection with a suitable least-privileged startup principal; demonstrate BLE and credential access before replacing the existing logon task. Do not enable automatic sign-in as a shortcut. *(Sources: H, R.)*
12. [ ] **VERIFY** — Verify actual screen-off collection through a full five-minute ThinkPad cycle; verify a newer SQLite row and cycle timestamp, not merely a power request. *(Sources: H.)*
13. [ ] **VERIFY** — Verify lid-closed operation if needed, safe cooling/ventilation and sleep-policy restoration; separately verify Mac screen-off and restart/login collection. *(Sources: R, H; derived acceptance detail.)*
14. [ ] **VERIFY** — Complete the owner-side Mac checklist: compare active probe/values with vendor app, record two consecutive scheduled captures and check logs; installation and previous live publishing already verified. *(Sources: R, T, J.)*
15. [ ] **PARTIAL** — PR #22 merged: local acceptance_evidence.py performs integrity-checked SQLite backup restoration into a disposable private directory and verifies matching logical contents/row count; source/live files untouched in synthetic tests on Linux and Intel Mac. Real selected backups from the owner devices and ongoing retention acceptance are still required.

## P1 — Reliability, credentials and release engineering

16. [ ] **BLOCKED: owner credential** — Create a dedicated least-privilege Gist read/write credential for the backup collector, store via interactive set-token, verify a real Gist revision and retire only the superseded collector credential. Preserve GitHub CLI credentials; Gist access is account-wide. *(Sources: H.)*
17. [ ] **BLOCKED: remote access** — Verify authenticated DadLAN/Action1/ForgeGrid access to the personal Mac and ThinkPad; establish a trusted read-only diagnostics path before any remote execution. *(Sources: H, U, J.)*
18. [ ] **PARTIAL** — PR #22 merged: local allowlisted diagnostic receipt for Mac and Windows reads the database without writes and reports measured freshness, row count, version, battery/queue where available; no tokens, raw climate values, paths or network transmission. Existing authenticated DadLAN/JoshHub integration and audited authorised restart remain blocked by trusted device access.
19. [ ] **PARTIAL** — Hardened pinned-commit Mac updater with exclusive lock, staging, safe rollback/unload, baseline-aware fresh-sample gate and atomic installed marker. CI passed 70 Intel Mac tests, Linux and synthetic lock/rollback checks (PR #20); owner-device acceptance and independent release-policy approval remain; do not activate remotely.
20. [ ] **PARTIAL** — Next Windows supervisor source requires local immutable commit/version/independent ZIP SHA-256 approval and rejects mismatching manifests, preserving existing probation and rollback. Existing installed 1.0.2 supervisor unchanged. 13 synthetic supervisor tests passed on Linux and Intel Mac (PR #20); approved release package, AutoPatch integration and actual local acceptance remain required.
21. [x] **VERIFIED COMPLETE (source/CI)** — Refactored HA rate gating and delivery into bounded helpers, added boundary/rejection/receipt regression tests, extended the complexity gate to extensions.py. PR #18 merged; full Intel Mac suite ran 64 tests, Linux suite and complexity gate passed. Actual owner-device release installation and real HA delivery remain tracked separately.
22. [ ] **TODO** — Re-enable and verify JoshHub hosted CI after billing/spending-limit issue is resolved; maintain passing tests, lint, types/build and AntiSlop checks. *(Sources: H, J.)*
23. [x] **VERIFIED COMPLETE** — Exact deployed source digest manifest recreated a READY preview (dpl_3yjscNDTo1WWomNhreBYWac77NpN) with all existing dashboard, history, feed, weather, setup, Fitbit and status routes HTTP 200, private unauthenticated health feed HTTP 401. Legacy redirect preview and production verified HTTP 307 to canonical routes (dpl_2gNPyS2TcoqcNPVyfsk2hM1uGReJ); old legacy deployment retained for rollback. PR #20 merged. Source references depend on Vercel retaining its uploaded files.
24. [ ] **PARTIAL** — Standalone Inkbird dashboard Chromium, Firefox and WebKit synthetic desktop/mobile/takeover/unavailable tests passed, PR #19 merged. Full JoshHub and actual production browser acceptance remain open.
25. [x] **VERIFIED COMPLETE** — Corrected current collector and short-link README: canonical address, sampling/publishing cadence, actual feed contents and privacy, merge path, installation status and Windows credential/startup guidance. PR #18 merged; historical handover checkpoints preserved.

## P1 — Alerts, reporting and data integrations

26. [ ] **PARTIAL** — Existing hourly JoshHub monitor was enabled but the recorded 4 Dec 20:00 AEDT invocation did not verify Inkbird due to a wider execution failure. Updated and re-read the existing task prompt to prioritise an independent short canonical-feed check before the large connector refresh; schedule unchanged. Actual subsequent delivery, outage deduplication and recovery remain unverified.
27. [ ] **VERIFY** — Verify real local daily (8 pm) and weekly (Sunday 6 pm) report generation against SQLite, including coverage, DST and missing observations. *(Sources: R.)*
28. [ ] **VERIFY / OPTIONAL** — If local AI commentary is desired, test actual DeepSeek or owner-controlled local Ollama replies; keep measured statistics authoritative and avoid sending private raw records. *(Sources: R, U.)*
29. [ ] **VERIFY / OPTIONAL** — If Gmail delivery is desired, configure it privately and verify actual daily/weekly delivery, retry receipts and duplicate handling. Do not assume SMTP is enabled. *(Sources: R.)*
30. [ ] **PARTIAL** — Verified recorded Daily Health & Office Climate task completed and generated the 4 Dec 20:00 AEDT report; delivery receipt and all report values not independently verified. The hourly task had an incomplete 20:00 run; prompt prioritisation updated (#26). Weekly/monthly/seasonal/annual report and subsequent hourly acceptance remain open.
31. [ ] **VERIFY / OPTIONAL** — Verify repeated real ThingSpeak uploads and correct public indoor metadata/temperature/humidity fields; dedupe against the canonical feed and do not expose private location. *(Sources: R, J.)*
32. [ ] **VERIFY / OPTIONAL** — Verify openSenseMap registration, authenticated repeated uploads and correct indoor box metadata; keep household box out of public Dubbo maps. *(Sources: R, J.)*
33. [ ] **BLOCKED / OPTIONAL** — Obtain Sensor.Community operator confirmation of genuine IBS-TH2 Plus indoor mapping before enabling; verify actual readings and attribution, or leave disabled. *(Sources: R.)*
34. [ ] **VERIFY / OPTIONAL** — Verify actual Home Assistant HTTPS delivery, rate gating, correct entities and error receipts; no HA installation assumed. *(Sources: R, T.)*
35. [x] **VERIFIED COMPLETE** — Verified source code fetches the existing Inkbird feed and checked private Supabase snapshots against 120 recent genuine primary observations: 19 exact matches for timestamp, temperature and humidity in 19 separate update minutes (13:56–19:12 AEDT, 4 Dec). No private values or credentials recorded. This proves repeated relay attribution, not full-resolution or backup-combined ingestion.
36. [ ] **TODO** — Complete repeated live Josh Monitor/JoshHub private source publication and deduplication checks across DadLAN, ThingSpeak/openSenseMap and the relay; do not copy household data to the public station directory. *(Sources: J.)*

## P2 — HealthLens and historical analysis dependencies

37. [ ] **BLOCKED: paired observations** — Accumulate and validate sufficient completed date-matched office climate/health observations (minimum 14 comparable dates for descriptive correlations); use source provenance and do not infer bedroom exposure or causality. *(Sources: U; prior private health work.)*
38. [ ] **TODO** — Locate remaining original Fitbit/Health Connect exports, reconcile and deduplicate the private longitudinal archive, verify per-metric coverage and distinguish estimates from measured values; health history alone cannot repair Inkbird gaps. *(Sources: Prior health archive audit; U.)*
39. [ ] **BLOCKED: quality gates** — Finish HealthLens PR #13 release: repair Earlier Sleep mobile overflow and existing CRAP4all SQLite-worker complexity failures, rerun full gates and authenticated browser checks, then merge/deploy private calendar, journal, weekly comparisons, CSV and persistent climate incident history. *(Sources: HL.)*
40. [ ] **VERIFY** — After HealthLens release, verify real private quarter-hour incident persistence, recovery history, journal access control and calendar/export accuracy; missing checks remain unknown. *(Sources: HL.)*
41. [ ] **BLOCKED: local machine / consent** — Test opt-in local-only Ollama health summaries on an owner-controlled host with an installed model, no cloud forwarding, and synthetic checks first. *(Sources: HL.)*
42. [ ] **BLOCKED: provider consent** — Additional wearable/workout providers (existing Strava/Withings) require authorised connections and genuine sessions if exercise/recovery comparisons are desired; do not invent training scores. *(Sources: HL; prior health integration work.)*

## P2 — Storm-awareness dependencies in JoshHub (not a safety guarantee)

43. [ ] **BLOCKED: licensed source** — Obtain authorised continuous lightning coverage / approved Blitzortung relay or equivalent; establish coverage and latency before any reduced-risk guidance. Current warehouse gaps cannot establish safety. *(Sources: H, J.)*
44. [ ] **PARTIAL** — Machine-readable official BOM NSW/ACT warning feed deployed and verified in JoshHub PR #101 per HANDOVER.md; approaching-storm detection and continuous source coverage remain outstanding. Keep unknown coverage grey. *(Sources: H, J.)*
45. [ ] **BLOCKED: owner browser** — Configure home coordinates locally in the owner's browser; verify persistence and no coordinate-bearing network requests. Keep exact coordinates private. *(Sources: H, J.)*
46. [ ] **PARTIAL** — Android Chromium emulation verified service worker registration and simulated notification/history (JoshHub PR #101). Real Android handset delivery and background push remain outstanding; open page required. *(Sources: H, J.)*
47. [ ] **VERIFY** — Verify storm guidance against continuous real source observations, stale/failed fetch, quiet-window reset and manual observations; keep electrical disconnection/reconnection a manual decision. *(Sources: H, J.)*

## P3 — Optional hardware and further engineering

48. [ ] **BLOCKED: hardware** — Confirm and fit compatible external IBS-TH2 Plus probe, verify placement and distinguish probe from ambient room measurement. *(Sources: U, T.)*
49. [ ] **BLOCKED: hardware / host** — Evaluate existing low-power Linux host or ESP32 BLE proxy with Home Assistant; validate sensor identity, both measurements, battery/RSSI, network reconnect and 48-hour overlap before considering retirement of current collector. *(Sources: U.)*
50. [ ] **BLOCKED: hardware** — Add a distinct measured NDIR CO₂ sensor (e.g. SCD40/SCD41), verify calibration and ventilation response; no inferred eCO₂. *(Sources: U.)*
51. [ ] **BLOCKED: hardware** — Add measured PM2.5 sensor (e.g. PMS5003), verify wiring, measurement quality and units; never infer particulates from humidity. *(Sources: U.)*
52. [ ] **BLOCKED: hardware** — Add second room sensor for continuous multi-room/bedroom measurements; verify identity, placement, overlap, deduplication and recovery. Existing private multi-file comparison is already deployed. *(Sources: U.)*
53. [ ] **OPTIONAL** — Package and sign/notarise Mac installer/menu companion if distributing it; verify clean install and login persistence without weakening Gatekeeper. *(Sources: R, T.)*
54. [ ] **OPTIONAL** — Support other Inkbird models requiring active connections only with verified protocol/model-specific tests; current IBS-TH2 Plus passive collector remains unchanged. *(Sources: R, T.)*
55. [ ] **PARTIAL — source/CI verified** — PR #21 merged; all four checks passed, including existing complexity gate. Actual combined feed confirms 13 iMac + 1 ThinkPad in 16:00–17:00 AEDT and 15 iMac + 4 ThinkPad in 17:00–18:00 AEDT, matching original primary count/statistics with zero shared five-minute slots. Separate recovery/combined statistics preserve original aggregates, and compatible summaries survive raw rollover. Live data-branch history still showed old format at verification; existing mirror must run reviewed source and preserve the genuine evidence before closure. No extra permanent individual-reading publication.

## Completed — do not reimplement

- Mac installation, scheduled readings, two-minute sampling, menu bar, approved-release updater, tested backup path and live feed. Physical restart/recovery acceptance still open above.
- Windows 1.0.2 installed and validated on battery with genuine upload, existing 20-minute failover / two-check failback logic, buffering, software restart and rollback; real physical acceptance remains open.
- Public archive, outdoor model comparison, dew point, humidity, heatmaps, calendar/seasonal/annual comparisons, thresholds, basic trends/anomaly screening, private multi-room CSV comparison and five-minute continuity view. PR #17 merged, four workflows passed and production verified; 4 Dec 19:04 AEDT primary observation and 47 archive hours were observed at audit. Rolling feed is not permanent full-resolution storage.
- JoshHub storm deployment completed in the later HANDOVER checkpoint; do not repeat the earlier CLI authorisation/deployment task. Manual observations, home-local coordinates, guidance state and browser notification scaffolding exist; continuous licensed coverage and real delivery remain open.
- Private health baseline deployed; HealthLens PR #13 is open and not released. Existing private connector status is ready, not proof of matched sensor relay or all source data.

## Source register and limits

- R: [collector README](README.md); U: [upgrade plan](UPGRADE_PLAN.md); T: [third-party/model notes](THIRD_PARTY.md); H: [operational handover](HANDOVER.md); S: [short-link README](short-link/README.md).
- J: JoshHub [Dubbo IoT](https://github.com/Parris-Tech-Services/JoshHub/blob/main/docs/DUBBO_IOT.md), [handoff](https://github.com/Parris-Tech-Services/JoshHub/blob/main/docs/DUBBO_IOT_HANDOFF.md), [project state](https://github.com/Parris-Tech-Services/JoshHub/blob/main/docs/PROJECT_STATE.md).
- HL: [JoshHealth PR #13](https://github.com/Parris-Tech-Services/JoshHealth/pull/13) and prior private health release verification. Do not copy private data or notes into this repository.
- [Continuity PR #17](https://github.com/Parris-Tech-Services/DadlanControlCentre/pull/17), [existing production dashboard](https://dadlan-inkbird.vercel.app/#continuity). Prior conversation acceptance evidence and derived acceptance details are explicitly labelled rather than claimed as existing source requirements.
- Reviewed dedicated Inkbird docs, relevant DadLAN/HealthLens and JoshHub project/task/monitoring handoff docs, and open Inkbird issue search in accessible repositories. No matching open issues were returned in DadLAN, JoshHub, JoshHealth or AntiSlop. Full portfolio-wide document sweep hit connector call limits; private JoshMemory handover record and AutoPatch issue search were inaccessible/unconfirmed. This is the consolidated list of **identified** items, not a claim that every historical file or private branch was exhaustively inspected. Keep this backlog current when new evidence becomes available.

## Owner's 12-item acceptance list (4 December 2026)

This scoreboard preserves the owner's exact remaining milestone order. The more detailed 55-item engineering backlog above remains authoritative for collector scope and evidence. Do not start physical interruption tests without an approved maintenance window.

1. [ ] Verify physical iMac shutdown and real ThinkPad takeover.
2. [ ] Verify automatic failback after iMac recovery.
3. [ ] Verify a real ThinkPad collection cycle with the display actually off.
4. [ ] Verify Windows restart/logon recovery and queue continuity.
5. [x] **COMPLETE — installed 4 December 2026:** native Windows Forms monitor is installed as the separate limited logon task `DadLAN Inkbird Tray`; its window `DadLAN Inkbird Monitor` was detected and successfully activated in the current Windows session. Collector task and database were left intact. This closes implementation/install; screen-off and reboot recovery remain owner items 3–4.
6. [ ] **PARTIAL — implementation added locally:** one-shot deduplicated low-battery, collector-stale, sync-pending and nearby-observation notification paths. Verify receipt/Focus Assist interaction on the real Windows desktop.
7. [ ] Verify Android background notifications on a real phone; the current page-open browser service worker is not background push.
8. [ ] Recover/establish an authorized reliable Blitzortung feed; indexed Parris-Tech-Services, JoshDashboard4 and JoshMemory searches found no relay endpoint.
9. [ ] Improve lightning coverage continuity; keep protection GREY while feed or home-radius coverage is insufficient.
10. [ ] Rotate to a dedicated short-expiry Gist read/write collector credential and verify a genuine upload.
11. [ ] Resolve account billing before hosted GitHub Actions can run; use local checks without paid usage until then.
12. [ ] Determine whether BLE and the per-user credential work before Windows user logon; do not replace the present logon task until proven.
