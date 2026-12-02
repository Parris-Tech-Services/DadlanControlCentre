# dadlan-inkbird.vercel.app

Short address for the Mac installer. The Vercel project `dadlan-inkbird` (team joshualparris-projects) deploys
only `vercel.json` from this folder. It proxies every path to the GitHub Pages copy that `.github/workflows/pages.yml`
builds from this repository, so the short link always serves the current installer and is never a second copy.

Redeploy after changing `vercel.json` (Vercel MCP `create_deployment` with this file, target `production`, or
`vercel deploy --prod` from this folder). Don't upload installer files to Vercel directly.
