# Architecture

```text
SMB mount metadata ───────┐
ForgeGrid local/API state ─┤
MeshCentral health + DB ───┼─> FleetStatusService ─> Next API / server UI
Action1 adapter skeleton ──┘
```

The machine registry is a static domain boundary containing DadLAN number, hostname, model, and mount path. It never uses an IP address as identity.

Each adapter is server-only and returns an observation with a state, label, detail, and observation time. SMB distinguishes a real CIFS mount from an empty directory and never recursively scans a Windows drive. Storage comes from Linux `statfs`. ForgeGrid reads its existing state model without altering scheduling. MeshCentral uses the verified local HTTPS console and NDJSON database; no custom remote desktop is implemented.

`getFleetSnapshot()` runs independent observations concurrently and applies fallbacks so one timeout cannot block the dashboard. React pages consume the aggregate snapshot rather than polling integrations from individual cards.

## Consolidated report handoff

DadLAN is the operations front door; AntiSlop is the quality engine and retains backwards-compatible report producers. ForgeGrid owns execution, AutoPatch owns patch policy, Action1 owns endpoint operations, and Doctor tools own diagnosis. JoshMemory's existing portfolio register and execution queue remain the canonical records; JoshHub owns personal navigation. This is a receipt bridge, not a new registry, authentication system or privileged executor.

On the authorised local workstation, create a private report directory outside all repositories (mode 700). Set DADLAN_REPORT_DIR in the DadLAN local environment. Generate reports from the AntiSlop checkout with Node 22.15+; use a temporary file then rename only after the CLI exits successfully. Example paths are placeholders; never commit reports or credentials.

```sh
# From the AntiSlop checkout; choose an existing private directory.
node tools/suite.mjs scan /path/to/trusted-draft.md > "$DADLAN_REPORT_DIR/antislop.tmp" && mv "$DADLAN_REPORT_DIR/antislop.tmp" "$DADLAN_REPORT_DIR/antislop.json"
node tools/suite.mjs autopatch > "$DADLAN_REPORT_DIR/autopatch.tmp" && mv "$DADLAN_REPORT_DIR/autopatch.tmp" "$DADLAN_REPORT_DIR/autopatch.json"
node tools/suite.mjs forgegrid https://COORDINATOR:8080 /private/public-cert.pem INDEPENDENT_SHA256 > "$DADLAN_REPORT_DIR/forgegrid.tmp" && mv "$DADLAN_REPORT_DIR/forgegrid.tmp" "$DADLAN_REPORT_DIR/forgegrid.json"
node tools/suite.mjs import fedora-doctor /private/scan.json > "$DADLAN_REPORT_DIR/fedora-doctor.tmp" && mv "$DADLAN_REPORT_DIR/fedora-doctor.tmp" "$DADLAN_REPORT_DIR/fedora-doctor.json"
node tools/suite.mjs import windows-doctor /private/windows.json > "$DADLAN_REPORT_DIR/windows-doctor.tmp" && mv "$DADLAN_REPORT_DIR/windows-doctor.tmp" "$DADLAN_REPORT_DIR/windows-doctor.json"
# On an authorised Mac, collect local-doctor JSON and transfer securely as mac-doctor.json.
```

For Action1 use the existing JoshDashboard4 security/autopatch-ai/integrations.py normalizer with the authorised organisation, not a new OAuth implementation. Save its normalized result as action1.json. Partial coverage remains partial; no endpoint names or credentials are shown. Source: https://github.com/joshualparris/JoshDashboard4/blob/main/security/autopatch-ai/INTEGRATIONS.md. Report freshness is based on the older of generated and received timestamps, not necessarily the underlying device scan time. Local files are untrusted receipts, not signed attestations. No per-device mapping inferred from aggregate counts. Missing or malformed files fail closed.

Start the DadLAN Next server locally with `npm run dev -- --hostname 127.0.0.1` and open /systems. Do not expose it to a public tunnel. This change does not start ForgeGrid or change its manual-only policy. Physical fleet, Action1 authentication, report transfer and deployed local runtime remain to be tested on the Fedora workstation. No static Pages changes.

### Explicit receipt collector (preferred to manual redirection)

From DadLAN's checkout on the authorised workstation:

```sh
export ANTISLOP_CHECKOUT=/absolute/path/to/AntiSlop
export DADLAN_REPORT_DIR="$HOME/.local/share/dadlan/reports"
mkdir -p "$DADLAN_REPORT_DIR" && chmod 700 "$DADLAN_REPORT_DIR"
npm run reports -- antislop /path/to/trusted-draft.md
npm run reports -- autopatch
npm run reports -- forgegrid https://COORDINATOR:8080 /private/public-cert.pem INDEPENDENT_SHA256
npm run reports -- fedora-doctor /private/scan.json
npm run reports -- windows-doctor /private/windows.json
# Mac only: npm run reports -- mac-doctor
```

The collector delegates to the installed AntiSlop compatibility CLI, uses a bounded child process without inherited API credentials, writes a private 0600 file atomically only on successful schema-matching output, and retains older receipts on errors (they become stale). It never starts services or patches. The Action1 provider still uses the separate existing JoshDashboard4 collector. macOS ACLs and Windows directory ACLs must be managed by the owner. The Next server needs the same DADLAN_REPORT_DIR and a local restart to load config.

### Follow-up from local verification (2 December)

Codex reported authenticated live reads of 19 Action1 endpoints (2 connected, 17 disconnected), and 12 ForgeGrid workers (0 online, 12 offline). These are dated observations, not a permanent fleet status. No distributed job was executed. AutoPatch's loopback service refused the connection. Fedora Doctor generated 1 critical, 4 warnings and 5 info in a quick scan; raw evidence stays private and requires review on the source machine. Windows and macOS real reports remain outstanding.

The receipt collector accepts the optional fourth ForgeGrid argument (private login-file path), using the authenticated AntiSlop CLI. Pull the latest AntiSlop first. Its Fedora importer now supports up to 64 MiB of local raw input, outputting only the compact summary; the dashboard uses the older source scan timestamp when available to prevent refreshing historical results by reimporting them. Actual report handoff to DadLAN remains to be verified locally.
