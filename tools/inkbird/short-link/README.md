# Inkbird production and legacy addresses

Canonical device dashboard and installer: https://dadlan-inkbird.vercel.app/ and https://dadlan-inkbird.vercel.app/setup. DadLAN Control Centre owns the source at live/inkbird/dashboard.html and live/inkbird/install.sh. JoshHub remains the canonical super-app.

The existing dadlan-inkbird Vercel project uses reviewed source uploads and preserves its Fitbit/API routes and configuration. The older claude-inkbird Vercel project was a raw-main proxy configured here. It is a legacy address; its history route previously returned 404. Do not create another project or replace the production configuration with this legacy proxy. Reconciliation and a reproducible deployment are tracked in TODO.md item 23.

Install or update only through the documented reviewed-release process. See [collector README](../README.md) and [handover](../HANDOVER.md).
