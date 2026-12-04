"""webtools.recon - find pages a site does not advertise.

Search engines and sitemaps only know what a site chose to publish. Campaign,
credits, promo and invite pages are routinely noindex or missing from the
sitemap (agentrun.ai/credits, 2026-12-04: 200, noindex, absent from
/site/sitemap.xml, invisible to every search index). This module enumerates
the path space directly and reads the raw HTML head, so those pages still show
up.

Pipeline
  1. robots.txt -> Sitemap: lines, plus the usual sitemap locations, expanded
     recursively (index files -> children).
  2. Homepage + RSC/Next flight payload -> every same-origin route string,
     including ones that never render as a visible link.
  3. Probe a promo-oriented path wordlist, read status + raw head for each.
  4. Soft-404 detection: a random missing path is fetched first; any 200 that
     matches its title/size/text hash is flagged as a shell, not reported as
     a page.
  5. Rank: noindex pages and promo copy ("claim", "credits", "free", "额度")
     float to the top; in_sitemap is recorded so "found but unlisted" is
     explicit.

CLI
  webtools recon agentrun.ai --max 40
  webtools recon agentrun.ai --json
  webtools recon xingmenai.com --relay --max 14   # direct blocked -> Firecrawl

--relay spends Firecrawl credits (1 per page) and is capped hard at 20.
"""
import hashlib
import json
import random
import re
import string
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

from ._paths import read_key
from .search import http_get, http_post

TIMEOUT = 14
WORKERS = 8
RELAY_CAP = 20

# Paths worth asking for. Promo/credit words first: those are the pages a site
# tends to keep out of its own navigation and sitemap.
WORDLIST = [
    "credits", "credit", "pricing", "plans", "plan", "promo", "promotion",
    "campaign", "launch", "giveaway", "claim", "redeem", "coupon", "bonus",
    "reward", "rewards", "referral", "refer", "invite", "invitation",
    "partner", "partners", "partnership", "affiliate", "ambassador",
    "free", "trial", "beta", "early-access", "waitlist", "preview",
    "student", "education", "startup", "startups", "enterprise", "business",
    "offers", "offer", "deals", "discount", "sale", "event", "webinar",
    "console", "dashboard", "app", "workspace", "cloud", "signup", "register",
    "login", "account", "billing", "settings", "status", "api", "docs",
    "guide", "tutorial", "changelog", "blog", "news", "about", "contact",
    "faq", "support", "community", "discord", "telegram", "careers", "jobs",
    "press", "brand", "media", "security", "trust", "terms", "privacy",
    "zh", "cn", "ja", "i18n",
]

PROMO_RE = re.compile(
    r"claim|credit|giveaway|free|promo|coupon|redeem|invite|referral|trial"
    r"|赠送|免费|额度|兑换|邀请|首充|试用",
    re.I,
)

ASSET_EXT = re.compile(
    r"\.(js|mjs|css|png|jpe?g|gif|svg|webp|avif|ico|woff2?|ttf|otf|mp4|webm"
    r"|mp3|wav|pdf|zip|gz|map|json|xml|txt)$",
    re.I,
)


# ------------------------------------------------------------------ fetch
def fetch(url, relay=False, retries=1):
    """Return dict(status, final_url, text, headers, error).

    Direct first (curl_cffi, proxy fallback handled inside webtools.search),
    optionally through Firecrawl when the site resets TLS from this network.
    One retry by default: single resets are routine on restricted networks.
    """
    if relay:
        return _relay_fetch(url)
    last = None
    for attempt in range(retries + 1):
        try:
            r = http_get(url, timeout=TIMEOUT)
            return {"status": r.status_code, "final_url": str(r.url),
                    "text": r.text or "", "headers": dict(r.headers or {}),
                    "error": None}
        except Exception as e:
            last = f"{type(e).__name__}: {e}"
            if attempt < retries:
                time.sleep(0.4)
    return {"status": None, "final_url": None, "text": "", "headers": {},
            "error": last}


_fc_used = 0


def _relay_fetch(url):
    """Firecrawl scrape -> rawHtml. 1 credit per call, capped by RELAY_CAP."""
    global _fc_used
    if _fc_used >= RELAY_CAP:
        return {"status": None, "final_url": None, "text": "", "headers": {},
                "error": "relay cap reached"}
    key = read_key("firecrawl")
    if not key:
        return {"status": None, "final_url": None, "text": "", "headers": {},
                "error": "firecrawl key missing"}
    _fc_used += 1
    try:
        r = http_post(
            "https://api.firecrawl.dev/v1/scrape",
            {"url": url, "formats": ["rawHtml"], "onlyMainContent": False,
             "timeout": 45000},
            headers={"Authorization": f"Bearer {key}"},
            timeout=70)
        data = r.json()
        if not data.get("success"):
            return {"status": None, "final_url": url, "text": "", "headers": {},
                    "error": f"relay: {str(data)[:160]}"}
        d = data.get("data") or {}
        return {"status": d.get("statusCode") or 200,
                "final_url": d.get("url") or url,
                "text": d.get("rawHtml") or d.get("html") or "",
                "headers": {}, "error": None}
    except Exception as e:
        return {"status": None, "final_url": url, "text": "", "headers": {},
                "error": f"relay {type(e).__name__}: {e}"}


# ------------------------------------------------------------------ parse
TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
META_RE = re.compile(r"<meta\s+[^>]*>", re.I)
ATTR_RE = re.compile(r'([a-zA-Z:_-]+)\s*=\s*"([^"]*)"')
SCRIPT_STYLE_RE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>",
                             re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")
CANONICAL_RE = re.compile(
    r'<link[^>]+rel="canonical"[^>]+href="([^"]+)"', re.I)


def _attrs(tag):
    return {k.lower(): v for k, v in ATTR_RE.findall(tag)}


def parse_head(html, headers):
    head = html[:200000]
    title = ""
    m = TITLE_RE.search(head)
    if m:
        title = re.sub(r"\s+", " ", m.group(1)).strip()

    metas = {}
    for tag in META_RE.findall(head):
        a = _attrs(tag)
        key = (a.get("name") or a.get("property")
               or a.get("itemprop") or "").lower()
        if key and a.get("content"):
            metas.setdefault(key, a["content"].strip())

    robots = " ".join(filter(None, [
        metas.get("robots", ""),
        (headers or {}).get("x-robots-tag", "") or
        (headers or {}).get("X-Robots-Tag", ""),
    ])).lower()

    canonical = ""
    cm = CANONICAL_RE.search(head)
    if cm:
        canonical = cm.group(1)

    return {
        "title": title,
        "description": metas.get("description", ""),
        "og_title": metas.get("og:title", ""),
        "og_description": metas.get("og:description", ""),
        "twitter_title": metas.get("twitter:title", ""),
        "robots": robots,
        "noindex": "noindex" in robots,
        "canonical": canonical,
    }


def visible_text(html, limit=600):
    body = SCRIPT_STYLE_RE.sub(" ", html)
    body = re.sub(r"<!--.*?-->", " ", body, flags=re.S)
    text = TAG_RE.sub(" ", body)
    text = (text.replace("&nbsp;", " ").replace("&amp;", "&")
                .replace("&quot;", '"').replace("&#39;", "'")
                .replace("&lt;", "<").replace("&gt;", ">"))
    return re.sub(r"\s+", " ", text).strip()[:limit]


ROUTE_RES = (
    re.compile(r'href\s*=\s*"(/[^"#?\s]*)'),        # plain markup
    re.compile(r'href\s*"\s*:\s*"(/[^"#?\s]*)'),    # RSC / Next flight
    re.compile(r'"href"\s*:\s*"(/[^"#?\s]*)'),      # plain JSON
)


def extract_routes(html, origin):
    """Same-origin routes from visible links and RSC/Next flight payloads.

    Flight data is escaped once (\\"href\\":\\"/x\\") and sometimes twice, so
    unescape twice before matching. origin is accepted for call-site symmetry;
    only path strings are returned.
    """
    text = html.replace("\\u002F", "/")
    for _ in range(2):
        text = text.replace('\\"', '"')
    routes = set()
    matches = []
    for rx in ROUTE_RES:
        matches += list(rx.finditer(text))
    for m in matches:
        path = m.group(1).split("?", 1)[0].split("#", 1)[0]
        if not path.startswith("/") or path.startswith("//"):
            continue
        if ASSET_EXT.search(path):
            continue
        if len(path) > 80 or "/_" in path:
            continue
        routes.add(path.rstrip("/") or "/")
    return routes


def sitemap_locs(xml):
    return re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", xml or "", re.I)


# ------------------------------------------------------------------ discovery
COMMON_SITEMAPS = ["/sitemap.xml", "/sitemap_index.xml", "/site/sitemap.xml",
                   "/blog/sitemap.xml", "/sitemap-index.xml",
                   "/sitemap/sitemap.xml"]


def collect_sitemap(origin, relay=False):
    """robots.txt + usual locations, expanded one level of sitemap indexes."""
    seen_urls, seen_maps = [], set()
    queue = []

    robots = fetch(urljoin(origin, "/robots.txt"), relay=relay)
    if robots["status"] == 200:
        queue += re.findall(r"(?im)^\s*sitemap:\s*(\S+)", robots["text"])
    # relay costs a credit per fetch: only the two likeliest locations
    guesses = COMMON_SITEMAPS[:2] if relay else COMMON_SITEMAPS
    queue += [urljoin(origin, p) for p in guesses]

    depth = 0
    while queue and depth < 2 and len(seen_maps) < 12:
        depth += 1
        nxt = []
        for sm in queue:
            if sm in seen_maps:
                continue
            seen_maps.add(sm)
            got = fetch(sm, relay=relay)
            if got["status"] != 200 or not got["text"].strip():
                continue
            locs = sitemap_locs(got["text"])
            if not locs:
                continue
            if (any(l.lower().endswith(".xml") or "sitemap" in l.lower()
                    for l in locs[:3])
                    and "<urlset" not in got["text"][:400].lower()):
                nxt += [l for l in locs if l not in seen_maps]
            else:
                seen_urls += [l for l in locs if l not in seen_urls]
        queue = nxt
    return seen_urls, sorted(seen_maps)


# ------------------------------------------------------------------ probe
def _sig(page):
    """Title + rough size + visible-text hash, used for soft-404 comparison."""
    return (page.get("title", ""), page.get("size", 0),
            page.get("text_hash", ""))


def _soft_same(a, b):
    if not a[0] or a[0] != b[0]:
        return False
    if a[2] and b[2] and a[2] != b[2]:
        return False
    big = max(a[1], b[1], 1)
    return abs(a[1] - b[1]) / big < 0.25


NOT_FOUND_RE = re.compile(r"page not found|not found|404|找不到|不存在", re.I)


def probe(url, origin, in_sitemap, relay=False):
    got = fetch(url, relay=relay)
    text = got["text"] or ""
    meta = parse_head(text, got["headers"])
    path = urlparse(url).path or "/"
    ok = got["status"] is not None and 200 <= got["status"] < 300
    rec = {
        "path": path,
        "url": url,
        "status": got["status"],
        "final_url": got["final_url"],
        "error": got["error"],
        "in_sitemap": in_sitemap,
        "size": len(text),
        "snippet": visible_text(text, 220),
        "ok": ok,
        **meta,
    }
    # a 404 body still ships a <title> and often a noindex meta: never let
    # those look like a hidden page
    rec["not_found"] = bool(ok and NOT_FOUND_RE.search(rec["title"]))
    rec["text_hash"] = hashlib.md5(
        rec["snippet"].encode("utf-8", "replace")).hexdigest()[:16]
    rec["promo_hit"] = bool(
        ok and PROMO_RE.search(f"{rec['title']} {rec['snippet']}"))
    score = 0
    if ok and not rec["not_found"]:
        score += 20
        if rec["noindex"]:
            score += 100
        if rec["promo_hit"]:
            score += 60
        if not in_sitemap:
            score += 15
    rec["score"] = score
    return rec


# ------------------------------------------------------------------ main
def recon(target, relay=False, max_probes=60, extra_paths=None,
          workers=WORKERS):
    global _fc_used
    _fc_used = 0                      # per-run budget, not per-process
    started = time.time()
    if relay:
        workers = min(workers, 3)     # Firecrawl rate-limits burst scrapes
    if "://" not in target:
        target = "https://" + target
    parsed = urlparse(target)
    origin = f"{parsed.scheme}://{parsed.netloc}"

    home = fetch(origin + "/", relay=relay)
    auto_relay = False
    if home["status"] is None and not relay:
        # direct is dead from this network: one relay attempt decides whether
        # the whole run has to go through Firecrawl. Cap it so a transient
        # failure cannot silently burn 60 credits.
        relay_try = fetch(origin + "/", relay=True)
        if relay_try["status"] is not None:
            relay, home, auto_relay = True, relay_try, True
            max_probes = min(max_probes, 10)

    blocked = None
    if home["status"] is None:
        blocked = home["error"]

    sitemap_urls, sitemaps = collect_sitemap(origin, relay=relay)
    sm_paths = {urlparse(u).path.rstrip("/") or "/" for u in sitemap_urls}

    routes = extract_routes(home["text"], origin) if home["text"] else set()

    missing = "/__recon_missing_" + "".join(
        random.choices(string.ascii_lowercase, k=10))
    base = probe(urljoin(origin, missing), origin, False, relay=relay)
    soft_ref = _sig(base) if base["status"] == 200 else None

    candidates = []
    for p in (extra_paths or []) + ["/" + w for w in WORDLIST]:
        candidates.append(p.rstrip("/") or "/")
    candidates += sorted(routes)

    seen, ordered = set(), []
    for p in candidates:
        if p in seen:
            continue
        seen.add(p)
        ordered.append(p)
    ordered = ordered[:max(0, max_probes)]

    records = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {
            pool.submit(probe, urljoin(origin, p), origin,
                        p in sm_paths, relay): p
            for p in ordered
        }
        for fut in as_completed(futures):
            try:
                records.append(fut.result())
            except Exception as e:
                records.append({"path": futures[fut], "error": str(e),
                                "status": None, "score": 0})

    notes = []
    if auto_relay:
        notes.append(f"direct blocked -> Firecrawl relay, capped at "
                     f"{max_probes} probes (pass --relay for a full run)")
    kept = []
    shells = 0
    for rec in records:
        if rec.get("ok") and soft_ref and _soft_same(_sig(rec), soft_ref):
            # Identical to a path that does not exist: either a soft-404 or a
            # client-rendered SPA shell. Raw HTML cannot tell those apart, so
            # flag instead of silently dropping.
            rec["soft404"] = True
            rec["score"] = 0
            shells += 1
            notes.append(f"shell/soft-404 (verify in a browser): {rec['path']}")
        kept.append(rec)

    kept.sort(key=lambda r: (-r.get("score", 0), r.get("path", "")))
    interesting = [r for r in kept if r.get("score", 0) >= 60
                   and not r.get("not_found") and not r.get("soft404")]

    for rec in interesting:
        if rec.get("noindex"):
            notes.append(
                f"noindex page reachable but invisible to search: {rec['path']}")
        if not rec.get("in_sitemap"):
            notes.append(f"200 but not in sitemap: {rec['path']}")

    return {
        "site": origin,
        "generated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "elapsed_s": round(time.time() - started, 1),
        "relay": relay,
        "auto_relay": auto_relay,
        "relay_credits": _fc_used,
        "blocked": blocked,
        "sitemap": {"count": len(sitemap_urls), "files": sitemaps,
                    "urls": sitemap_urls[:400]},
        "homepage": {"status": home["status"],
                     "routes": len(routes),
                     "route_sample": sorted(routes)[:60]},
        "probes": len(kept),
        "live": sum(1 for r in kept if r.get("ok")),
        "shells": shells,
        "interesting": interesting,
        "all": kept,
        "notes": notes[:40],
    }


def print_human(result):
    print(f"=== site_recon {result['site']}")
    if result["relay"]:
        print(f"relay: firecrawl ({result['relay_credits']} credits)")
    if result["blocked"]:
        print(f"!! direct unreachable: {result['blocked']}")
        print("   retry with --relay (Firecrawl) if the site blocks this network")
    sm = result["sitemap"]
    print(f"sitemap: {sm['count']} urls from {len(sm['files'])} file(s)")
    print(f"homepage routes: {result['homepage']['routes']}  "
          f"probes: {result['probes']} ({result.get('live', 0)} live, "
          f"{result.get('shells', 0)} shell/soft-404)  "
          f"{result.get('elapsed_s', 0)}s")
    print("--- interesting")
    if not result["interesting"]:
        print("(none)")
    for r in result["interesting"]:
        flags = []
        if r.get("noindex"):
            flags.append("NOINDEX")
        if not r.get("in_sitemap"):
            flags.append("not-in-sitemap")
        if r.get("promo_hit"):
            flags.append("promo-copy")
        print(f"{r['path']:<32} {r.get('status')}  "
              f"{' '.join(flags):<34} {r.get('title', '')[:70]}")
        if r.get("snippet"):
            print(f"    {r['snippet'][:150]}")
    print("--- notes")
    for n in result["notes"][:15]:
        print("  " + n)
