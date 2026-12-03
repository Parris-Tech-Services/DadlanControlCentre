# Fitbit sync for macOS (Google Health API)

Pulls daily Fitbit summaries (steps, distance, heart rate, resting heart rate, HRV, SpO₂, breathing rate and
sleep) from Google's cloud every 20 minutes and publishes them as public JSON for dashboards and AI agents.

Google switched off the old Fitbit Web API on 2 November 2026. Its replacement, the Google Health API, needs
an OAuth client from your own Google Cloud project, which you set up once.

## Install

1. In Google Cloud (project `joshhealth`): enable the **Google Health API**, set the Audience to External and
   Testing with yourself as a test user, then go to **Clients → Create client → Desktop app → Download JSON**.
   Leave the file in Downloads. Leave the Branding page's links blank: a personal app in Testing needs no
   verification.
2. On the Mac, in Terminal:

   ```
   curl -fsSL https://claude-inkbird.vercel.app/fitbit | bash
   ```

   It installs a private Python, finds the client file, asks whether to publish (and reuses the Inkbird GitHub
   token if there is one), opens Google sign-in, syncs once and adds a LaunchAgent that syncs every 20 minutes.

At the "Google hasn't verified this app" screen choose Continue: it's your own app. Allow every box.

Besides the core metrics it also tries floors, calories, active zone minutes, active minutes, time in heart-rate zones, sedentary periods, altitude, weight, body fat, workouts, VO2 max, sleep temperature and heart-rate zones. Every number Google returns is kept as `<type>_<field>`; types your account doesn't have are listed in `errors`.

Running the installer again on a Mac that's already set up just updates the app: no questions, no new sign-in.

## The weekly sign-in

Google expires sign-ins for apps in Testing after 7 days. When that happens, the sync job opens a Google
sign-in tab and shows a notification (at most once every 12 hours). You can also open **Reconnect Fitbit**
from Spotlight at any time.

## Where the data goes

| What | Address |
|---|---|
| Public gist (each sync) | shown by `status`; file `google-health.json` |
| Public repo, latest | https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/data/fitbit/latest.json |
| Public repo, all history | https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/data/fitbit/history.json |
| Short link | https://claude-inkbird.vercel.app/fitbit.json |

The repo copies are refreshed about every 10 minutes by `.github/workflows/public-data.yml` (`tools/public-data/mirror.py`), which
needs no token. Public repo history keeps every past value.

Feed shape (`schema: 1`): `days[]` with `date` plus whichever metrics were measured; `fields` explains each
key and unit; `errors` lists metrics Google refused (for example `HTTP 403 PERMISSION_DENIED`). A missing
value means no measurement, not zero. Sleep counts on the day you woke up.

## Commands

All files live in `~/Library/Application Support/DadLAN/Fitbit` (owner-only). Run with
`"~/Library/Application Support/DadLAN/Fitbit/venv/bin/python" ".../app/fitbit_sync.py" <command>`:
`status`, `sync`, `connect`, `install`, `uninstall`, `self-test`. Logs: `logs/sync.log`.

Your Google client file and sign-in stay on the Mac and are never published.

## Private publishing transition
The owner may migrate an existing collector using its existing authenticated GitHub CLI session. The destination is the private JoshHub repository on its non-deployed monitor-connector-data branch; the command refuses any unverified visibility, missing branch, stale local feed, failed write or mismatching readback. It changes local publishing settings only after verification, and does not remove previously public copies or alter Inkbird's separately authorised public station.

After updating the installed collector, run its `migrate-private` command using the same local Python environment. No new secret is written to the repo. The CLI needs contents access to the private repository. Do not use a work or client account. Existing private snapshot consumers should switch to the authenticated source before removing old public copies. Historic public caches/Git revisions may persist; coordinate cleanup separately.
