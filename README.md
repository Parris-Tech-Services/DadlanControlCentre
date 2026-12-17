# Parris Home Lab Control Centre

Personal infrastructure maintained by Josh Parris, independent of DadLAN Australia. Legacy repository names, API URLs, installed service labels and storage paths are compatibility identifiers, not branding; do not rename without a verified migration.

Parris Home Lab Control Centre is the server-side orchestration dashboard for the personal home lab fleet. It is an observation and navigation layer over the systems that already own each workflow.

The September 2026 rollout expanded the tracked Windows fleet to **12 machines**: Laptop #01–#11 plus **JParrisDesktop**, which now hosts LANCommander Server v2.1.15. AVANCE-WS7 Fedora remains the control-plane workstation used for diagnostics and automation.

## Roles

- **Action1**: fleet administration and automation
- **MeshCentral**: interactive remote control
- **SMB**: mounted Windows filesystem access
- **ForgeGrid**: compute workers and jobs, now manual/on-demand rather than auto-starting
- **Jenkins**: CI and builds (planned)
- **LANCommander**: active games catalogue/deployment service on JParrisDesktop

## September 2026 rollout

The current operational snapshot is visible in the app at `/rollout` and documented in:

- [LANCommander rollout — 14 Sep 2026](docs/LANCOMMANDER-ROLLOUT-2026-09-14.md)
- [Windows fleet optimisation — 14 Sep 2026](docs/FLEET-OPTIMISATION-2026-09-14.md)
- [SSD evidence reconstruction — 25 Sep 2026](docs/SSD-EVIDENCE-2026-09-25.md)
- [SSD inventory chat transcript — 25 Sep 2026](docs/SSD-CHAT-TRANSCRIPT-2026-09-25.md)
- [SSD upgrade source chat — 16 Sep 2026](docs/SSD-UPGRADE-SOURCE-CHAT-2026-09-16.md)
- [Fleet hardware / RAM / upgrade chat transcript — 24–25 Sep 2026](docs/FLEET-HARDWARE-RAM-UPGRADES-CHAT-2026-09-24-25.md)
- [DadLAN RAM / SSD / gaming capability chat — 17–25 Sep 2026](docs/DADLAN-RAM-SSD-GAMING-CHAT-2026-09-17-25.md)
- [Laptop inventory conversation — 3 Aug 2026](docs/LAPTOP-INVENTORY-CONVERSATION-2026-08-03.md)
- [Full DadLAN hardware inventory — 27 records (20 laptops + 7 desktop/AIO), reconciled 9 Oct 2026](docs/data/laptop-inventory-2026-08-03.csv)
- [Inventory reconciliation, source evidence, uncertainty and known gaps — 9 Oct 2026](docs/DADLAN-INVENTORY-RECONCILIATION-2026-10-09.md)
- [HP ProBook 450 G5 — 9 Oct repair and hardware confirmation](docs/HP-PROBOOK-450-G5-2026-10-09.md)
- [Laptop #10 Hitachi disk preservation — Clonezilla session, 14 Oct 2026 (completion unverified)](docs/backup-records/2026-10-14-dadlan-laptop10-hitachi-to-usb21.md)
- [USB #21 — 32 GB General UDisk backup destination and verification status](docs/usb-inventory/USB-21-2026-10-14.md)

Highlights include the v2.1.15 server rollout, #03/#07 subnet repair, ForgeGrid manual-only policy, performance cleanup, LCX staging state, Laptop #10 x64 remediation path, legacy `kb.dadlan.au` HTTP 500 diagnosis, and the still-open Teeworlds visible-launch canary.

The full CSV is a **historical working catalogue** spanning the 12 actively configured DadLAN Windows clients and additional photographed/repair machines. It is not a live Action1 inventory or a physical stocktake. The original CSV filename is retained for existing links; see the reconciliation note for evidence and unresolved duplicate identities.

## Development

```bash
npm install
npm run dev
```

Open `http://localhost:3000`. The server reads SMB mount metadata and disk statistics from `/mnt/dadlan`, ForgeGrid local state from `/home/josh/dev/6 Laptops/ForgeGrid/forgegrid-data`, and MeshCentral state from its local installation. Optional settings are documented in `.env.example`.

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Integration adapters run only on the server and return normalized observations to `FleetStatusService`. A slow or unavailable integration is isolated with timeouts/fallback values; browser code never receives credentials.

## Security

The control features are intended for local/LAN use. Keep `.env` private. V1 has no destructive operations, no arbitrary shell execution, no Windows permission changes, and no Defender/firewall changes.

A public/static deployment may be used to review the rollout documentation and UI, but it does **not** have direct reachability to private DadLAN SMB, MeshCentral, Action1 or LANCommander endpoints unless an explicitly secured bridge is added later. No API credentials or secrets belong in the repository or public deployment.

## Current limitations

Action1 remains an interface-only adapter inside this web app even though external rollout tooling uses the Action1 API. ForgeGrid V1 reads local coordinator state and does not schedule jobs. MeshCentral reports console health and known-device records but delegates remote control to MeshCentral. The file browser, terminal and Jenkins integrations are intentionally not implemented. LANCommander live health is documented and operational externally; a read-only in-app LANCommander adapter remains a future integration.

## Roadmap

1. Add a read-only LANCommander health/catalogue adapter.
2. Verify Action1 API access through a server-side adapter without exposing credentials.
3. Match ForgeGrid worker identities to DadLAN hostnames while preserving manual-only startup policy.
4. Add event/activity and performance-baseline history.
5. Add safe file navigation and delegated actions.
6. Add Jenkins read-only health integration.

## Consolidated operations reports

Open `/systems` in the local server for quality, ForgeGrid, AutoPatch, Action1 and Doctor reports. The panel reads fixed filenames from an explicitly configured private `DADLAN_REPORT_DIR`, showing allowlisted counts and receipt age only. It does not run jobs or patches. [Local collection and handoff](docs/ARCHITECTURE.md#consolidated-report-handoff). Bind the private dashboard to loopback; do not deploy live reports to Pages.
