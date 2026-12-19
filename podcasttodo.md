# Podcast Integration TODO

**Decision:** Add.
**Topic bank:** homelab, Linux, networking, self-hosting, hardware, local AI.

## TODO
- [x] Curate about 25 Spotify episodes for homelab/local-compute learning.
- [x] Add a collapsed bottom dock: **🎧 Listen to a different homelab podcast**.
- [x] One tap selects/loads another episode; remember recent selections and avoid immediate repeats.
- [x] Use Spotify embed/deep links without assuming autoplay.
- [ ] Keep machine health, worker state and operational alerts visually primary.
- [x] Tag episodes by Linux, networking, hardware, self-hosting and local AI.
- [x] Add mobile/a11y support and tests for selection/persistence/broken entries.

## Shared direction
Use the reusable **Josh Podcast Dock** pattern with a data-driven episode bank.

## 19 December · local source verification

Used the JoshHub episode catalogue and launcher with local assets. Tested the launcher and dock in an isolated Chromium page at 360px with the shell script tag, including Enter activation, duplicate and invalid records, reload persistence and media interruption. The multi-topic variant also covers topic switches and child-only markers. Spotify frames were blocked during testing. Live Spotify playback and hosted full-page acceptance remain unverified.
