# Fitbit sync for macOS (Google Health API)

Pulls daily Fitbit summaries (steps, distance, heart rate, resting heart rate, HRV, SpO₂, breathing rate and
sleep) from Google's cloud every 20 minutes and keeps them on the Mac. If you opt in, it also publishes them as JSON
for dashboards and AI agents.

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

   It installs a private Python, finds the client file, asks whether to publish (default: no), opens Google
   sign-in, syncs once and adds a LaunchAgent that syncs every 20 minutes.

At the "Google hasn't verified this app" screen choose Continue: it's your own app. Allow every box.

Besides the core metrics it also tries floors, calories, active zone minutes, active minutes, time in heart-rate zones, sedentary periods, altitude, weight, body fat, workouts, VO2 max, sleep temperature and heart-rate zones. Every number Google returns is kept as `<type>_<field>`; types your account doesn't have are listed in `errors`.

Running the installer again on a Mac that's already set up just updates the app: no questions, no new sign-in.

## The weekly sign-in

Google expires sign-ins for apps in Testing after 7 days. When that happens, the sync job opens a Google
sign-in tab and shows a notification (at most once every 12 hours). You can also open **Reconnect Fitbit**
from Spotlight at any time.

## Publishing (off unless you choose it)

The summaries are health data (sleep, activity, heart rate) tied to your GitHub account, so the installer asks:

1. **Publish to a GitHub Gist? [y/N]**: Return means no, and nothing leaves the Mac.
2. If yes: **make it public? [y/N]**: Return means a **secret gist**: unlisted and not on your profile, but anyone
   with the link can read it. Answer yes only if you want a **public gist**, which is listed on your profile and
   copied into this public repo (latest plus every past day, kept permanently in its history).

| Choice | Where it goes |
|---|---|
| Off (default) | `~/Library/Application Support/DadLAN/Fitbit/fitbit.json` only |
| Secret gist | the gist shown by `status` (file `google-health.json`) |
| Public | the public gist, plus https://raw.githubusercontent.com/Parris-Tech-Services/DadlanControlCentre/data/fitbit/latest.json, `.../data/fitbit/history.json` and the short link https://claude-inkbird.vercel.app/fitbit.json |

Publishing needs a GitHub token with the `gist` scope. The installer reuses one already on the Mac (from an
earlier setup or the Inkbird installer) only after checking it: it creates and deletes a small secret gist, and
explains a 401 (token wrong, expired or revoked), 403 (no permission to write gists) or 404 (wrong account) in
plain English. A token that fails the check is never saved.

To change your choice later, open **Fitbit Publishing** from Spotlight (or run the `publishing` command). GitHub
can't change a gist's visibility, so switching makes a new gist; the old one is left alone and `status` shows its
address so you can delete it. Turning publishing off stops updates but deletes nothing. Days already copied to the
public repo stay in its history.

Installs from before this setting keep doing what they did: if you said yes to the old "publish publicly"
question, the feed stays public until you change it.

The repo copies are refreshed about every 10 minutes by `.github/workflows/public-data.yml`
(`tools/public-data/mirror.py`), which needs no token and only ever reads **public** gists.

Feed shape (`schema: 1`): `days[]` with `date` plus whichever metrics were measured; `fields` explains each
key and unit; `errors` lists metrics Google refused (for example `HTTP 403 PERMISSION_DENIED`). A missing
value means no measurement, not zero. Sleep counts on the day you woke up.

## Commands

All files live in `~/Library/Application Support/DadLAN/Fitbit` (owner-only). Run with
`"~/Library/Application Support/DadLAN/Fitbit/venv/bin/python" ".../app/fitbit_sync.py" <command>`:
`status`, `sync`, `connect`, `publishing`, `install`, `uninstall`, `self-test`. Logs: `logs/sync.log`.
`status` shows the publishing choice, the gist address, whether publishing is currently failing (and why), and any
earlier gists still online.

Your Google client file and sign-in stay on the Mac and are never published.
