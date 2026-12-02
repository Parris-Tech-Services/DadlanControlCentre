# claude-inkbird.vercel.app

Short address for the Mac installer: open https://claude-inkbird.vercel.app on the Mac, or run
`curl -fsSL https://claude-inkbird.vercel.app/install.sh | bash`.

The Vercel project `claude-inkbird` (team joshualparris-projects) deploys only `vercel.json` from this folder.
It proxies `/` and `/install.sh` to `live/inkbird/` on the `main` branch via raw.githubusercontent.com. `install.sh`
then downloads `tools/inkbird` from GitHub's tarball of `main`. Nothing is copied to Vercel, so the link always
serves the current version. It deliberately doesn't use GitHub Pages: while the repo's Pages source is
"Deploy from a branch", the branch build and the Actions deploy overwrite each other.

Redeploy only after changing `vercel.json` (Vercel MCP `create_deployment` with this file, target `production`,
or `vercel deploy --prod` from this folder).

`dadlan-inkbird.vercel.app` is a separate project another agent created with a hand-uploaded ZIP. It is not
built from this repo.
