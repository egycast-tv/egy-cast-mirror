#!/usr/bin/env python3
"""Mirror https://egy-cast.pages.dev into a static tree for GitHub Pages.

- Crawls the live site (HTML pages plus the JS/JSON/logo assets they use).
- Skips .apk binaries; their links keep pointing at egy-cast.pages.dev.
- Rewrites the site's own root-absolute / pages.dev URLs so they resolve under
  the GitHub Pages base path. Stream URLs (any other host) are never touched.
"""
import json
import os
import posixpath
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

SRC = os.environ.get("SRC", "https://egy-cast.pages.dev").rstrip("/")
ORIGIN = re.match(r"https?://[^/]+", SRC).group(0)
BASE = os.environ.get("BASE_PATH", "").rstrip("/")   # "" for a root Pages site
OUT = os.environ.get("OUT", "_site")
MAX_FILES = int(os.environ.get("MAX_FILES", "8000"))
UA = "egy-cast-mirror/1.0 (+https://github.com/abdeltwab77/egy-cast-mirror)"

SEEDS = [
    "/", "/tv", "/apk", "/preview/", "/contact", "/privacy",
    "/manifest.webmanifest", "/robots.txt",
    "/channels.json", "/appdata/index.json", "/appdata/channels.json",
    "/app-servers.json",
    "/logo-index.json", "/aliases.json", "/hls.min.js", "/js/relay-config.js",
    "/preview/streams.json", "/preview/bake.js", "/preview/i18n-ui.js",
    "/preview/data-iptv.js", "/hero.webp",
    "/all.m3u", "/all-working.m3u", "/all-working-v2.m3u", "/all-streams.m3u",
    "/inactive.m3u",
]

TEXT_EXT = (".html", ".htm", ".js", ".json", ".css", ".webmanifest", ".txt",
            ".m3u", ".xml", ".svg")
SKIP_EXT = (".apk", ".zip", ".aab")

RE_ABS_URL = re.compile(r"https?://egy-cast\.pages\.dev[^\s\"'<>()\\,;]*")
RE_ATTR = re.compile(r"(?:href|src|data-src|poster)=\"([^\"]+)\"")
RE_CSSURL = re.compile(r"url\(\s*['\"]?([^)'\"]+)")
RE_JSFETCH = re.compile(r"[\"'](/(?:js|preview|appdata|logos|apk|p)/[^\"']*)[\"']")


def fetch(path):
    url = path if path.startswith("http") else ORIGIN + path
    for attempt in range(3):
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read()
        except urllib.error.HTTPError as e:
            loc = e.headers.get("Location") if e.headers else None
            if e.code in (301, 302, 307, 308) and loc:
                if loc.startswith(ORIGIN):
                    return fetch(loc[len(ORIGIN):] or "/")
                return e.code, "", b""
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            return e.code, "", b""
        except Exception:
            if attempt < 2:
                time.sleep(1.5 * (attempt + 1))
                continue
            return 0, "", b""
    return 0, "", b""


def norm(u):
    """Turn a discovered reference into a site path like /tv or /logos/x.webp."""
    u = u.strip()
    if not u or u.startswith(("data:", "mailto:", "tel:", "javascript:", "#", "blob:")):
        return None
    if u.startswith("//"):
        u = "https:" + u
    if u.startswith(ORIGIN):
        u = u[len(ORIGIN):] or "/"
    elif u.startswith("http://") or u.startswith("https://"):
        return None  # another host: never mirrored, never rewritten
    if not u.startswith("/"):
        return None  # relative refs stay relative and keep working
    u = urllib.parse.urldefrag(u)[0].split("?", 1)[0]
    if not u or u == "/":
        return "/"
    if u.lower().endswith(SKIP_EXT):
        return None
    return u


def discover(text):
    found = set()
    for rx in (RE_ABS_URL, RE_ATTR, RE_CSSURL, RE_JSFETCH):
        for m in rx.findall(text):
            p = norm(m)
            if p:
                found.add(p)
    return found


def json_paths(obj, base_dir):
    """Paths referenced inside a JSON file (relative ones resolved against its folder)."""
    out = set()

    def walk(o):
        if isinstance(o, dict):
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
        elif isinstance(o, str):
            v = o.strip()
            if len(v) < 200 and re.fullmatch(r"[A-Za-z0-9._/-]+\.json", v):
                out.add(v if v.startswith("/") else posixpath.normpath(posixpath.join(base_dir, v)))

    walk(obj)
    return out


def target_path(p):
    """Where a site path is stored in the mirror tree."""
    if p == "/":
        return "index.html"
    clean = p.lstrip("/")
    if clean.endswith("/"):
        return clean + "index.html"
    last = clean.rsplit("/", 1)[-1]
    if "." not in last:            # extensionless page route: /tv -> tv/index.html
        return clean + "/index.html"
    return clean


def main():
    os.makedirs(OUT, exist_ok=True)
    seen = {}          # site path -> stored rel path
    bodies = {}        # site path -> decoded text (for rewriting)
    queue = list(SEEDS)
    queued = set(queue)
    errors = []
    total = 0

    def grab(p):
        status, ctype, body = fetch(p)
        return p, status, ctype, body

    while queue and len(seen) < MAX_FILES:
        batch = [p for p in queue[:500] if p not in seen]
        del queue[:500]
        if not batch:
            continue
        with ThreadPoolExecutor(max_workers=24) as pool:
            results = list(pool.map(grab, batch))
        for p, status, ctype, body in results:
            if p in seen:
                continue
            if status != 200 or not body:
                errors.append([p, status])
                continue
            rel = target_path(p)
            seen[p] = rel
            total += len(body)
            out_path = os.path.join(OUT, rel)
            os.makedirs(os.path.dirname(out_path) or OUT, exist_ok=True)
            with open(out_path, "wb") as f:
                f.write(body)
            if rel.endswith(TEXT_EXT) or "json" in ctype or "javascript" in ctype or "html" in ctype:
                try:
                    text = body.decode("utf-8")
                except UnicodeDecodeError:
                    continue
                bodies[p] = text
                found = discover(text)
                if rel.endswith(".json"):
                    try:
                        found |= json_paths(json.loads(text), posixpath.dirname(p) or "/")
                    except Exception:
                        pass
                for cand in found:
                    cand = norm(cand)
                    if cand and cand not in queued:
                        queued.add(cand)
                        queue.append(cand)

    # rewrite map: site path -> what a link inside the mirror should point at
    rewrite = {}
    for p, rel in seen.items():
        if p == "/":
            rewrite[p] = BASE + "/"
        elif rel.endswith("/index.html"):
            rewrite[p] = BASE + "/" + rel[: -len("index.html")]
        else:
            rewrite[p] = BASE + "/" + rel
    ordered = sorted(rewrite.items(), key=lambda kv: len(kv[0]), reverse=True)

    changed = 0
    for p, text in bodies.items():
        new = text
        for src_path, dst in ordered:
            if src_path == "/":
                continue
            new = new.replace(ORIGIN + src_path, dst)
            rx = re.compile(r'(["\'(=])' + re.escape(src_path) + r'(?=[?"\')\s])')
            new = rx.sub(lambda m: m.group(1) + dst, new)
        new = new.replace('href="/"', 'href="%s/"' % BASE)
        new = new.replace("href='/'", "href='%s/'" % BASE)
        if new != text:
            changed += 1
            with open(os.path.join(OUT, seen[p]), "w", encoding="utf-8") as f:
                f.write(new)
            bodies[p] = new

    leftover = []
    for p, text in bodies.items():
        hits = re.findall(r"https://egy-cast\.pages\.dev/[^\s\"'<>()\\,;]*", text)
        hits = [h for h in hits if "/apk/" not in h]
        if hits:
            leftover.append([p, len(hits), hits[:3]])

    stray_rx = re.compile(
        r'["\'(=]/(?:js|preview|appdata|logos|apk)/[^\s"\')]*'
        r'|["\'(=]/(?:channels|aliases|logo-index|app-servers)\.json[^\s"\')]*'
        r'|["\'(=]/(?:hls\.min\.js|manifest\.webmanifest|hero\.webp|apple-touch-180\.png|inactive\.m3u|all[^"\')]*\.m3u)')
    strays = []
    for p, text in bodies.items():
        hits = stray_rx.findall(text)
        if hits:
            strays.append([p, len(hits), hits[:3]])

    with open(os.path.join(OUT, ".nojekyll"), "w") as f:
        f.write("")

    if "/" not in seen or len(seen) < 200:
        print("REFUSING TO PUBLISH: mirror looks incomplete (%d files)" % len(seen))
        return 1

    print(json.dumps({
        "files": len(seen),
        "bytes": total,
        "rewritten_files": changed,
        "error_count": len(errors),
        "errors": errors[:30],
        "leftover_pages_dev_refs": leftover[:10],
        "stray_root_paths": strays[:10],
        "base_path": BASE,
        "source": SRC,
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
