# egy-cast-mirror

Automatic copy of **https://egy-cast.pages.dev** (Egy-Cast) served on GitHub Pages, so the
site also opens on networks where Cloudflare is blocked.

- **Live mirror:** https://abdeltwab77.github.io/egy-cast-mirror/
- **Source of truth:** https://egy-cast.pages.dev — the mirror only copies it. Nothing here is
  edited by hand; any change made in this repo is overwritten by the next sync.
- **How it syncs:** `.github/workflows/sync.yml` runs every 30 minutes (and on demand from the
  Actions tab). It crawls the live site with `.github/scripts/mirror.py`, rewrites the site's own
  root-absolute and `egy-cast.pages.dev` links to this Pages base path, and publishes the result.
- **APK files are not copied.** The `/apk` page's download buttons keep pointing at
  `egy-cast.pages.dev/apk/...`, so the mirror stays small.
- **Stream URLs are never touched** — channels keep pointing at their original hosts.
- If a sync finds too few files (site down or changed shape), it stops and leaves the last good
  version live instead of publishing an empty site.

Known limits: channels whose stream is plain `http` are played through the relay worker defined in
`js/relay-config.js` on the live site; that relay is Cloudflare-hosted, so those channels may not
play on a network that blocks Cloudflare even when this mirror opens.
