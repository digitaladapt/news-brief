"""Source collectors: RSS/Atom feeds, Reddit (OAuth -> Arctic Shift -> Google News), CISA KEV."""
import fcntl
import html
import json
import re
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

import feedparser
import requests

from . import config
from .db import utcnow

UA_HEADERS = {"User-Agent": config.USER_AGENT, "Accept": "*/*"}
# Some feeds (Nature) reject a browser-looking UA; a couple of sites (CBC) reject a
# bot-looking one. fetch_rss retries with this before giving up.
PLAIN_HEADERS = {"User-Agent": "news-brief/0.1 (personal news brief; +https://news.devgnome.com)", "Accept": "*/*"}
REDDIT_API = "https://arctic-shift.photon-reddit.com/api/posts/search"
REDDIT_OAUTH_TOKEN_URL = "https://www.reddit.com/api/v1/access_token"
REDDIT_OAUTH_API = "https://oauth.reddit.com"
REDDIT_WINDOW_H = 36
REDDIT_KEEP_PER_SUB = 14
_reddit_token_cache = {"value": "", "expires": 0.0}


def strip_html(text: str, limit: int = 400) -> str:
    if not text:
        return ""
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    t = re.sub(r"(?s)<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:limit]


def _iso_from_struct(st) -> str | None:
    if not st:
        return None
    try:
        return datetime(*st[:6], tzinfo=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return None


def _iso_from_epoch(ts) -> str | None:
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return None


def _upsert_item(conn, source_id, external_id, title, link, discussion_url, author,
                 snippet, published_at, score=None, num_comments=None):
    conn.execute(
        """
        INSERT INTO items (source_id, external_id, title, link, discussion_url, author,
                           snippet, published_at, first_seen, score, num_comments)
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(source_id, external_id) DO UPDATE SET
            title = excluded.title,
            link = COALESCE(excluded.link, items.link),
            snippet = CASE WHEN length(COALESCE(excluded.snippet,'')) > 0
                           THEN excluded.snippet ELSE items.snippet END,
            score = COALESCE(excluded.score, items.score),
            num_comments = COALESCE(excluded.num_comments, items.num_comments)
        """,
        (source_id, external_id, title[:500], link, discussion_url, (author or "")[:120],
         snippet or "", published_at, utcnow(), score, num_comments),
    )


def fetch_rss(conn, source) -> int:
    r = requests.get(source["url"], headers=UA_HEADERS, timeout=25)
    r.raise_for_status()
    parsed = feedparser.parse(r.content)
    entries = parsed.entries[:40]
    if not entries and parsed.bozo and not getattr(parsed, "version", ""):
        # some feeds serve a browser-UA block page; retry with the plain UA
        r = requests.get(source["url"], headers=PLAIN_HEADERS, timeout=25)
        r.raise_for_status()
        parsed = feedparser.parse(r.content)
        entries = parsed.entries[:40]
        if not entries and parsed.bozo and not getattr(parsed, "version", ""):
            raise ValueError("not a valid feed")
    n = 0
    for e in entries:
        title = strip_html(e.get("title", ""), 300)
        link = e.get("link") or ""
        if not title:
            continue
        ext_id = str(e.get("id") or link or title)[:500]
        published = _iso_from_struct(e.get("published_parsed") or e.get("updated_parsed"))
        if not published:
            published = _iso_from_epoch(e.get("created_parsed")) if e.get("created_parsed") else None
        summary = e.get("summary") or ""
        if not summary and e.get("content"):
            summary = e["content"][0].get("value", "")
        snippet = strip_html(summary, 400)
        _upsert_item(conn, source["id"], ext_id, title, link, None,
                     e.get("author", ""), snippet, published or utcnow())
        n += 1
    return n


def _reddit_oauth_token(force=False) -> str:
    """client_credentials token for a Reddit 'script' app (cached until ~1 min before expiry)."""
    if not force and _reddit_token_cache["value"] and time.time() < _reddit_token_cache["expires"] - 60:
        return _reddit_token_cache["value"]
    r = requests.post(
        REDDIT_OAUTH_TOKEN_URL,
        data={"grant_type": "client_credentials"},
        auth=(config.REDDIT_CLIENT_ID, config.REDDIT_CLIENT_SECRET),
        headers={"User-Agent": config.REDDIT_USER_AGENT},
        timeout=20,
    )
    if r.status_code != 200:
        raise ValueError(f"oauth token {r.status_code}: {r.text[:100]}")
    j = r.json()
    _reddit_token_cache["value"] = j.get("access_token", "")
    _reddit_token_cache["expires"] = time.time() + float(j.get("expires_in") or 3600)
    if not _reddit_token_cache["value"]:
        raise ValueError("oauth token: empty access_token")
    return _reddit_token_cache["value"]


def _reddit_provider_oauth(sub: str) -> list[dict]:
    """Tier 1: official Reddit API (needs REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET)."""
    headers = {"User-Agent": config.REDDIT_USER_AGENT, "Accept": "application/json"}
    for attempt in (0, 1):
        headers["Authorization"] = "Bearer " + _reddit_oauth_token(force=bool(attempt))
        r = requests.get(f"{REDDIT_OAUTH_API}/r/{sub}/top",
                         params={"t": "day", "limit": 50, "raw_json": 1},
                         headers=headers, timeout=25)
        if r.status_code == 401 and attempt == 0:
            continue  # token expired between cache and call; refresh once
        if r.status_code != 200:
            raise ValueError(f"oauth api {r.status_code}: {r.text[:100]}")
        children = ((r.json() or {}).get("data") or {}).get("children") or []
        return [c.get("data", {}) for c in children if isinstance(c, dict) and isinstance(c.get("data"), dict)]
    raise ValueError("oauth api: unauthorized")


def _reddit_provider_arctic(sub: str) -> list[dict]:
    """Tier 2: Arctic Shift archive API (no auth; third-party, can be down)."""
    after = (datetime.now(timezone.utc) - timedelta(hours=REDDIT_WINDOW_H)).strftime("%Y-%m-%dT%H:%M:%S")
    delay = 2.0
    last = ""
    for _attempt in range(3):
        try:
            r = requests.get(REDDIT_API, params={"subreddit": sub, "limit": 100, "sort": "desc",
                                                  "sort_type": "created_utc", "after": after},
                             headers=UA_HEADERS, timeout=45)
        except requests.RequestException as exc:
            last = f"{type(exc).__name__}: {str(exc)[:80]}"
            time.sleep(delay)
            delay *= 2
            continue
        if r.status_code == 200:
            try:
                data = (r.json() or {}).get("data")
            except ValueError:
                data = None
            if data is not None:
                return list(data)
        last = f"HTTP {r.status_code}: {r.text[:100]}"
        if r.status_code not in (422, 429, 500, 502, 503, 504):
            break
        time.sleep(delay)
        delay *= 2
    raise ValueError(last or "arctic-shift busy")


def _reddit_provider_google(sub: str) -> list[dict]:
    """Tier 3: Google News index for the subreddit (titles + links only, no scores)."""
    q = urllib.parse.quote(f"site:reddit.com/r/{sub} when:2d")
    url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    r = None
    for delay in (0, 6, 18):  # Google News RSS 429s if queried in a burst
        if delay:
            time.sleep(delay)
        r = requests.get(url, headers=UA_HEADERS, timeout=25)
        if r.status_code == 200:
            break
    r.raise_for_status()
    parsed = feedparser.parse(r.content)
    out = []
    for e in parsed.entries[:30]:
        title = re.sub(r"\s+[-–]\s+(Reddit|r/[A-Za-z0-9_]+)\s*$", "", (e.get("title") or "").strip())
        if not title:
            continue
        out.append({
            "title": title,
            "link": e.get("link") or "",
            "published_at": _iso_from_struct(e.get("published_parsed") or e.get("updated_parsed")),
            "ext_id": "gn:" + str(e.get("id") or e.get("link") or title)[:400],
        })
    return out


def _normalise_reddit_post(p: dict) -> dict | None:
    """Arctic Shift / Reddit API post dict -> our common shape (None = skip)."""
    title = (p.get("title") or "").strip()
    if not title or title.startswith("[ Removed") or title in ("[removed]", "[deleted]"):
        return None
    if (p.get("author") or "") in ("[deleted]", "AutoModerator") or p.get("stickied"):
        return None
    permalink = p.get("permalink") or ""
    discussion = ("https://www.reddit.com" + permalink) if permalink else None
    url = p.get("url") or ""
    return {
        "ext_id": "t3_" + str(p.get("id")),
        "title": title,
        "link": url if url else discussion,
        "discussion": discussion,
        "author": "u/" + (p.get("author") or ""),
        "snippet": strip_html(p.get("selftext") or "", 360),
        "published_at": _iso_from_epoch(p.get("created_utc")),
        "score": p.get("score"),
        "num_comments": p.get("num_comments"),
    }


def _store_reddit_posts(conn, source, posts: list[dict]) -> int:
    """Upsert normalised posts; skip ones already stored under another provider (same title)."""
    n = 0
    for p in posts:
        dup = conn.execute(
            "SELECT 1 FROM items WHERE source_id=? AND lower(title)=lower(?) AND external_id<>? LIMIT 1",
            (source["id"], p["title"], p["ext_id"])).fetchone()
        if dup is not None:
            continue  # same post arrived earlier through a different provider
        _upsert_item(conn, source["id"], p["ext_id"], p["title"], p.get("link"), p.get("discussion"),
                     p.get("author"), p.get("snippet") or "", p.get("published_at") or utcnow(),
                     score=p.get("score"), num_comments=p.get("num_comments"))
        n += 1
    return n


def _reddit_provider_doorman(sub: str) -> list[dict]:
    """Tier 0: doorman gateway (a signed-in browser session held by that service)."""
    if not (config.DOORMAN_URL and config.DOORMAN_TOKEN):
        raise ValueError("doorman not configured")
    r = requests.get(f"{config.DOORMAN_URL}/api/reddit/r/{sub}/top",
                     params={"t": "day", "limit": 50},
                     headers={"Authorization": f"Bearer {config.DOORMAN_TOKEN}",
                              "Accept": "application/json"},
                     timeout=90)
    if r.status_code != 200:
        raise ValueError(f"doorman HTTP {r.status_code}: {r.text[:100]}")
    out = []
    for p in (r.json() or {}).get("posts") or []:
        if not isinstance(p, dict) or not p.get("title"):
            continue
        out.append({
            "ext_id": "t3_" + str(p.get("id")),
            "title": p["title"].strip(),
            "link": p.get("url") or p.get("permalink") or "",
            "discussion": p.get("permalink"),
            "author": ("u/" + p["author"]) if p.get("author") else None,
            "snippet": strip_html(p.get("selftext") or "", 360),
            "published_at": _iso_from_epoch(p.get("created_utc")),
            "score": p.get("score"),
            "num_comments": p.get("num_comments"),
        })
    return out


def fetch_reddit(conn, source) -> tuple[int, str]:
    """Reddit fetcher with a provider chain.

    Tier 0: doorman gateway — signed-in session (if DOORMAN_URL/TOKEN are set)
    Tier 1: official Reddit OAuth API (if REDDIT_CLIENT_ID/SECRET are set)
    Tier 2: Arctic Shift (no auth, third-party archive API)
    Tier 3: Google News `site:reddit.com/r/<sub>` index (titles/links only)
    Returns (stored_count, provider_name); the provider ends up in the source status.
    """
    sub = source["url"].strip().strip("/").replace("r/", "")
    candidates = []  # (name, fn, shape) — shape: normalized | raw | google
    if config.DOORMAN_URL and config.DOORMAN_TOKEN:
        candidates.append(("doorman", _reddit_provider_doorman, "normalized"))
    if config.REDDIT_CLIENT_ID and config.REDDIT_CLIENT_SECRET:
        candidates.append(("reddit-oauth", _reddit_provider_oauth, "raw"))
    candidates += [("arctic-shift", _reddit_provider_arctic, "raw"),
                   ("google-news", _reddit_provider_google, "google")]
    errors = []
    for name, fn, shape in candidates:
        try:
            raw = fn(sub)
        except Exception as exc:  # provider failed — try the next tier
            errors.append(f"{name}: {str(exc)[:120]}")
            continue
        if shape == "google":
            posts = [{"ext_id": x["ext_id"], "title": x["title"], "link": x["link"], "discussion": None,
                      "author": None, "snippet": "", "published_at": x.get("published_at"),
                      "score": None, "num_comments": None} for x in raw]
        elif shape == "normalized":
            posts = list(raw)
        else:
            posts = [np for np in (_normalise_reddit_post(p) for p in raw) if np]
        if not posts:
            errors.append(f"{name}: no posts")
            continue
        if shape != "google":
            posts.sort(key=lambda p: ((p.get("score") or 0) + 2 * (p.get("num_comments") or 0)), reverse=True)
        posts = posts[:REDDIT_KEEP_PER_SUB]
        n = _store_reddit_posts(conn, source, posts)
        time.sleep(0.5 if shape == "google" else 1.0)  # be polite
        return n, name
    raise ValueError("all reddit providers failed — " + " | ".join(errors))


def fetch_kev(conn, source) -> int:
    r = requests.get(source["url"], headers=UA_HEADERS, timeout=30)
    r.raise_for_status()
    vulns = (r.json() or {}).get("vulnerabilities") or []
    cutoff = (datetime.now(timezone.utc) - timedelta(days=21)).strftime("%Y-%m-%d")
    recent = [v for v in vulns if (v.get("dateAdded") or "") >= cutoff]
    recent.sort(key=lambda v: v.get("dateAdded") or "", reverse=True)
    n = 0
    for v in recent[:40]:
        cve = v.get("cveID") or ""
        title = f"{cve}: {v.get('vendorProject','')} {v.get('product','')} — {v.get('vulnerabilityName','')}".strip()
        snippet = strip_html(
            (v.get("shortDescription") or "")
            + (" Required action: " + v["requiredAction"] if v.get("requiredAction") else "")
            + (" Due: " + v["dueDate"] if v.get("dueDate") else ""),
            420,
        )
        _upsert_item(
            conn, source["id"], cve, title[:300],
            f"https://nvd.nist.gov/vuln/detail/{cve}",
            "https://www.cisa.gov/known-exploited-vulnerabilities-catalog",
            "CISA KEV", snippet,
            (v.get("dateAdded") or "") + "T00:00:00Z",
        )
        n += 1
    return n


FETCHERS = {"rss": fetch_rss, "reddit": fetch_reddit, "kev": fetch_kev}


def prune(conn):
    """Drop old items that never made it into a brief."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=60)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute(
        """DELETE FROM items WHERE published_at < ?
           AND id NOT IN (SELECT item_id FROM brief_items)""",
        (cutoff,),
    )


def collect_all(conn, only_id=None, log=print) -> list[dict]:
    """Fetch every enabled source once. Returns a per-source summary."""
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    lock = open(config.DATA_DIR / "collect.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        log("collect: another run is in progress; skipping")
        return [{"skipped": "already running"}]
    results = []
    try:
        q = "SELECT * FROM sources WHERE enabled = 1" + (" AND id = ?" if only_id else "") + " ORDER BY id"
        rows = conn.execute(q, (only_id,) if only_id else ()).fetchall()
        for source in rows:
            fetcher = FETCHERS.get(source["kind"])
            t0 = time.time()
            try:
                if not fetcher:
                    raise ValueError(f"unknown kind {source['kind']!r}")
                res = fetcher(conn, source)
                if isinstance(res, tuple):
                    n, note = res[0], str(res[1])
                else:
                    n, note = res, ""
                status = f"ok: {n} items" + (f" ({note})" if note else "")
                conn.execute(
                    "UPDATE sources SET last_fetch=?, last_status=?, last_count=? WHERE id=?",
                    (utcnow(), status, n, source["id"]),
                )
                results.append({"source": source["name"], "section": source["section"],
                                "ok": True, "count": n, "provider": note,
                                "seconds": round(time.time() - t0, 1)})
            except Exception as exc:  # keep going; record the failure
                status = f"error: {type(exc).__name__}: {str(exc)[:200]}"
                conn.execute(
                    "UPDATE sources SET last_fetch=?, last_status=?, last_count=0 WHERE id=?",
                    (utcnow(), status, source["id"]),
                )
                results.append({"source": source["name"], "section": source["section"],
                                "ok": False, "error": str(exc)[:200]})
            conn.commit()
            log(f"[{source['section']}] {source['name']}: {status}")
        prune(conn)
        conn.commit()
    finally:
        fcntl.flock(lock, fcntl.LOCK_UN)
        lock.close()
    return results
