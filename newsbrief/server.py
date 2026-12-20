"""Web UI + JSON API for news-brief (Flask)."""
import hashlib
import hmac
import json
import os
import re
import sqlite3
import subprocess
import urllib.request
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

from flask import (Flask, g, jsonify, redirect, render_template, request,
                   session, url_for)

from . import config
from . import db as dbm

SECTION_ORDER = ["world", "us", "local", "tech", "security", "science", "homelab", "misc"]
SECTION_LABELS = {
    "world": "World", "us": "US", "local": "Local · Virginia", "tech": "Tech",
    "security": "Security", "science": "Science", "homelab": "Homelab & Reddit",
    "misc": "Misc",
}


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

def _now():
    return dbm.utcnow()


def _parse_iso(ts):
    if not ts:
        return None
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        try:
            return datetime.fromisoformat(ts.replace("Z", "+00:00"))
        except ValueError:
            return None


def _age(ts):
    dt = _parse_iso(ts)
    if not dt:
        return ""
    mins = max(0, int((datetime.now(timezone.utc) - dt).total_seconds() // 60))
    if mins < 60:
        return f"{mins}m ago"
    if mins < 48 * 60:
        return f"{mins // 60}h ago"
    return f"{mins // (24 * 60)}d ago"


def _norm_link(link):
    if not link:
        return ""
    try:
        p = urlparse(link.strip())
        q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
             if not k.lower().startswith("utm_") and k.lower() not in ("fbclid", "gclid")]
        p = p._replace(query=urlencode(q), fragment="", scheme="https", netloc=p.netloc.lower())
        return urlunparse(p).rstrip("/")
    except Exception:
        return link


def _notify(message):
    # preferred: post straight to ntfy (works in the container)
    if config.NTFY_SERVER_URL and config.NTFY_PUBLISH_TOPIC:
        try:
            url = f"{config.NTFY_SERVER_URL}/{config.NTFY_PUBLISH_TOPIC}"
            headers = {
                "Title": config.NTFY_TITLE,
                "Tags": config.NTFY_TAGS,
                "Priority": config.NTFY_PRIORITY,
                "Markdown": "yes",
            }
            if config.NTFY_TOKEN:
                headers["Authorization"] = f"Bearer {config.NTFY_TOKEN}"
            req = urllib.request.Request(url, data=message.encode("utf-8"),
                                         headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=15) as resp:
                return 200 <= resp.status < 300
        except Exception:
            pass
    # fallback: host-side helper script
    try:
        script = config.NOTIFY_SCRIPT
        if script and os.access(script, os.X_OK):
            subprocess.run([script, message, "--title", "News Brief"],
                           timeout=25, capture_output=True)
            return True
    except Exception:
        pass
    return False


def get_db():
    if "db" not in g:
        g.db = dbm.connect()
    return g.db


def item_feedback_state(conn, brief_id):
    """Latest value per (item, kind) for a brief."""
    rows = conn.execute(
        "SELECT item_id, kind, value FROM feedback WHERE brief_id=? AND item_id IS NOT NULL ORDER BY id",
        (brief_id,)).fetchall()
    state = {}
    for r in rows:
        state.setdefault(r["item_id"], {})[r["kind"]] = r["value"]
    return state


def brief_payload(conn, b):
    rows = conn.execute(
        """SELECT bi.id AS bi_id, bi.item_id, bi.position, bi.section, bi.summary, bi.why,
                  i.title, i.link, i.discussion_url, i.published_at, i.snippet, i.score,
                  i.num_comments, i.author,
                  s.name AS source_name, s.section AS source_section, s.kind AS source_kind
           FROM brief_items bi
           JOIN items i ON i.id = bi.item_id
           JOIN sources s ON s.id = i.source_id
           WHERE bi.brief_id = ? ORDER BY bi.position""", (b["id"],)).fetchall()
    state = item_feedback_state(conn, b["id"])
    items = []
    for r in rows:
        st = state.get(r["item_id"], {})
        items.append({
            "position": r["position"],
            "item_id": r["item_id"],
            "section": r["section"] or r["source_section"],
            "title": r["title"],
            "link": r["link"],
            "discussion": r["discussion_url"],
            "source": r["source_name"],
            "published_at": r["published_at"],
            "age": _age(r["published_at"]),
            "summary": r["summary"],
            "why": r["why"],
            "score": r["score"],
            "comments": r["num_comments"],
            "feedback": {"sentiment": st.get("sentiment", ""), "volume": st.get("volume", "")},
        })
    return {
        "id": b["id"],
        "date": b["date"],
        "status": b["status"],
        "intro": b["intro"],
        "created_at": b["created_at"],
        "published_at": b["published_at"],
        "url": f"{config.SITE_URL}/b/{b['date']}",
        "items": items,
    }


def recent_feedback(conn, limit=100, unprocessed=False, since_id=None):
    sql = """SELECT f.id, f.brief_id, f.item_id, f.kind, f.value, f.note, f.created_at,
                    f.processed_at, b.date AS brief_date, i.title AS item_title,
                    i.link AS item_link, s.name AS source_name
             FROM feedback f
             LEFT JOIN briefs b ON b.id = f.brief_id
             LEFT JOIN items i ON i.id = f.item_id
             LEFT JOIN sources s ON s.id = i.source_id
             WHERE 1=1"""
    args = []
    if unprocessed:
        sql += " AND f.processed_at IS NULL"
    if since_id:
        sql += " AND f.id > ?"
        args.append(since_id)
    sql += " ORDER BY f.id DESC LIMIT ?"
    args.append(limit)
    rows = conn.execute(sql, args).fetchall()
    return [{
        "id": r["id"], "brief_date": r["brief_date"], "item_id": r["item_id"],
        "item_title": r["item_title"], "item_link": r["item_link"],
        "source": r["source_name"], "kind": r["kind"], "value": r["value"],
        "note": r["note"], "created_at": r["created_at"],
        "processed_at": r["processed_at"],
    } for r in reversed(rows)]


# --------------------------------------------------------------------------
# app factory
# --------------------------------------------------------------------------

def create_app():
    dbm.init_db()
    app = Flask(__name__)
    app.secret_key = config.SECRET_KEY
    app.config.update(
        SESSION_COOKIE_NAME="nb_session",
        SESSION_COOKIE_SAMESITE="Strict",
        SESSION_COOKIE_HTTPONLY=True,
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )

    @app.teardown_appcontext
    def _close_db(exc):
        conn = g.pop("db", None)
        if conn is not None:
            conn.close()

    # ---- auth ------------------------------------------------------------

    def logged_in():
        return bool(session.get("auth"))

    def login_required(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if not logged_in():
                if request.path.startswith("/ui/") or request.path.startswith("/api/"):
                    return jsonify({"error": "login required"}), 401
                return redirect(url_for("login", next=request.full_path))
            return fn(*a, **kw)
        return wrapper

    def api_auth(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            tok = ""
            h = request.headers.get("Authorization", "")
            if h.lower().startswith("bearer "):
                tok = h[7:].strip()
            tok = tok or request.headers.get("X-API-Token", "")
            ok = bool(config.API_TOKEN) and hmac.compare_digest(tok, config.API_TOKEN)
            if not ok:
                return jsonify({"error": "unauthorized"}), 401
            return fn(*a, **kw)
        return wrapper

    def _pw_ok(candidate: str) -> bool:
        if not config.WEB_PASSWORD:
            return False
        a = hashlib.sha256(candidate.encode()).hexdigest()
        b = hashlib.sha256(config.WEB_PASSWORD.encode()).hexdigest()
        return hmac.compare_digest(a, b)

    # ---- UI routes -------------------------------------------------------

    @app.route("/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            if _pw_ok(request.form.get("password", "")):
                session["auth"] = True
                session.permanent = True
                nxt = request.form.get("next") or request.args.get("next") or "/"
                if not nxt.startswith("/") or nxt.startswith("//"):
                    nxt = "/"
                return redirect(nxt)
            error = "Wrong password."
        return render_template("login.html", error=error,
                               next=request.args.get("next", "/")), (401 if error else 200)

    @app.route("/logout", methods=["GET", "POST"])
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.route("/")
    @login_required
    def home():
        conn = get_db()
        row = conn.execute("SELECT * FROM briefs WHERE status='ready' ORDER BY date DESC LIMIT 1").fetchone()
        if row is None:
            return render_template("empty.html", site_url=config.SITE_URL,
                                   nav="today")
        return redirect(f"/b/{row['date']}")

    @app.route("/b/<date>")
    @login_required
    def view_brief(date):
        conn = get_db()
        b = conn.execute("SELECT * FROM briefs WHERE date=?", (date,)).fetchone()
        if b is None:
            return render_template("empty.html", site_url=config.SITE_URL,
                                   nav="today", not_found=date), 404
        payload = brief_payload(conn, b)
        try:
            dt = datetime.strptime(date, "%Y-%m-%d")
            payload["date_human"] = dt.strftime("%A, %B ") + str(dt.day) + dt.strftime(", %Y")
        except ValueError:
            payload["date_human"] = date
        # group items by section in SECTION_ORDER
        grouped = {}
        for it in payload["items"]:
            grouped.setdefault(it["section"], []).append(it)
        sections = [(s, SECTION_LABELS.get(s, s.title()), grouped[s])
                    for s in SECTION_ORDER if s in grouped]
        for s in grouped:
            if s not in SECTION_ORDER:
                sections.append((s, s.title(), grouped[s]))
        prev_b = conn.execute(
            "SELECT date FROM briefs WHERE status='ready' AND date < ? ORDER BY date DESC LIMIT 1",
            (date,)).fetchone()
        next_b = conn.execute(
            "SELECT date FROM briefs WHERE status='ready' AND date > ? ORDER BY date ASC LIMIT 1",
            (date,)).fetchone()
        return render_template("brief.html", b=payload, sections=sections,
                               prev_date=prev_b["date"] if prev_b else None,
                               next_date=next_b["date"] if next_b else None,
                               today=dbm.today_local(), nav="today")

    @app.route("/archive")
    @login_required
    def archive():
        conn = get_db()
        rows = conn.execute(
            """SELECT b.date, b.status, b.published_at, b.intro, COUNT(bi.id) AS n
               FROM briefs b LEFT JOIN brief_items bi ON bi.brief_id = b.id
               GROUP BY b.id ORDER BY b.date DESC LIMIT 180""").fetchall()
        briefs = [{
            "date": r["date"], "status": r["status"], "published_at": r["published_at"],
            "intro": r["intro"], "count": r["n"], "age": _age(r["published_at"]),
        } for r in rows]
        return render_template("archive.html", briefs=briefs, nav="archive")

    @app.route("/sources", methods=["GET"])
    @login_required
    def sources_page():
        conn = get_db()
        rows = conn.execute("SELECT * FROM sources ORDER BY section, name").fetchall()
        sources = [dict(r) for r in rows]
        for s in sources:
            s["last_fetch_age"] = _age(s["last_fetch"]) if s["last_fetch"] else "never"
        add_msg = request.args.get("msg")
        return render_template("sources.html", sources=sources, nav="sources",
                               section_labels=SECTION_LABELS, msg=add_msg)

    @app.route("/sources/add", methods=["POST"])
    @login_required
    def sources_add():
        conn = get_db()
        name = (request.form.get("name") or "").strip()
        url = (request.form.get("url") or "").strip()
        section = (request.form.get("section") or "misc").strip()
        kind = (request.form.get("kind") or "rss").strip()
        if name and url and kind in ("rss", "reddit", "kev"):
            try:
                conn.execute(
                    "INSERT INTO sources (name, url, section, kind, created_at) VALUES (?,?,?,?,?)",
                    (name[:100], url[:500], section[:30], kind, _now()))
                conn.commit()
                return redirect("/sources?msg=added")
            except sqlite3.IntegrityError:
                return redirect("/sources?msg=duplicate")
        return redirect("/sources?msg=invalid")

    @app.route("/sources/<int:sid>/toggle", methods=["POST"])
    @login_required
    def sources_toggle(sid):
        conn = get_db()
        conn.execute("UPDATE sources SET enabled = 1 - enabled WHERE id=?", (sid,))
        conn.commit()
        return redirect("/sources")

    @app.route("/sources/<int:sid>/delete", methods=["POST"])
    @login_required
    def sources_delete(sid):
        conn = get_db()
        conn.execute("DELETE FROM items WHERE source_id=?", (sid,))
        conn.execute("DELETE FROM sources WHERE id=?", (sid,))
        conn.commit()
        return redirect("/sources")

    @app.route("/taste")
    @login_required
    def taste_page():
        conn = get_db()
        t = conn.execute("SELECT * FROM taste WHERE id=1").fetchone()
        hist = conn.execute(
            "SELECT id, note, created_at, length(content) AS n FROM taste_history ORDER BY id DESC LIMIT 20").fetchall()
        fb = recent_feedback(conn, limit=80)
        return render_template("taste.html", taste=t, history=[dict(h) for h in hist],
                               feedback=fb, nav="taste")

    @app.route("/ui/feedback", methods=["POST"])
    @login_required
    def ui_feedback():
        data = request.get_json(silent=True) or {}
        conn = get_db()
        kind = data.get("kind", "")
        value = (data.get("value") or "").strip()
        note = (data.get("note") or "").strip()
        brief_id = data.get("brief_id")
        item_id = data.get("item_id")
        if kind not in ("sentiment", "volume", "note"):
            return jsonify({"error": "bad kind"}), 400
        if kind == "sentiment" and value not in ("up", "down", ""):
            return jsonify({"error": "bad value"}), 400
        if kind == "volume" and value not in ("more", "less", ""):
            return jsonify({"error": "bad value"}), 400
        if kind == "note" and not note:
            return jsonify({"error": "empty note"}), 400
        conn.execute(
            "INSERT INTO feedback (brief_id, item_id, kind, value, note, created_at) VALUES (?,?,?,?,?,?)",
            (brief_id, item_id, kind, value, note[:2000] or None, _now()))
        conn.commit()
        state = {}
        if item_id is not None and brief_id is not None:
            state = item_feedback_state(conn, brief_id).get(item_id, {})
        return jsonify({"ok": True, "state": state})

    # ---- API -------------------------------------------------------------

    @app.route("/api/health")
    def api_health():
        conn = get_db()
        n_items = conn.execute("SELECT COUNT(*) AS n FROM items").fetchone()["n"]
        n_briefs = conn.execute("SELECT COUNT(*) AS n FROM briefs WHERE status='ready'").fetchone()["n"]
        return jsonify({"ok": True, "items": n_items, "ready_briefs": n_briefs,
                        "today": dbm.today_local()})

    @app.route("/api/stats", methods=["GET"])
    @api_auth
    def api_stats():
        conn = get_db()
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).strftime("%Y-%m-%dT%H:%M:%SZ")
        by_section = {}
        for r in conn.execute(
            """SELECT s.section, COUNT(DISTINCT s.id) AS sources,
                      (SELECT COUNT(*) FROM items i JOIN sources s2 ON s2.id = i.source_id
                        WHERE s2.section = s.section AND i.first_seen >= ?) AS new_24h
               FROM sources s WHERE s.enabled = 1 GROUP BY s.section ORDER BY s.section""", (cutoff,)):
            by_section[r["section"]] = {"sources": r["sources"], "new_24h": r["new_24h"]}
        errors = [dict(r) for r in conn.execute(
            "SELECT name, section, last_fetch, last_status FROM sources WHERE enabled=1 AND last_status LIKE 'error%'")]
        return jsonify({
            "today": dbm.today_local(),
            "items_total": conn.execute("SELECT COUNT(*) AS n FROM items").fetchone()["n"],
            "by_section": by_section,
            "errors": errors,
        })

    @app.route("/api/collect", methods=["POST"])
    @api_auth
    def api_collect():
        from .collect import collect_all
        conn = get_db()
        results = collect_all(conn)
        ok = sum(1 for r in results if r.get("ok"))
        return jsonify({"ok": True, "sources_ok": ok, "sources_total": len(results),
                        "results": results})

    @app.route("/api/sources", methods=["GET"])
    @api_auth
    def api_sources():
        conn = get_db()
        rows = conn.execute("SELECT * FROM sources ORDER BY section, name").fetchall()
        return jsonify({"sources": [dict(r) for r in rows]})

    @app.route("/api/sources", methods=["POST"])
    @api_auth
    def api_source_add():
        data = request.get_json(silent=True) or {}
        name, url = (data.get("name") or "").strip(), (data.get("url") or "").strip()
        section, kind = (data.get("section") or "misc").strip(), (data.get("kind") or "rss").strip()
        if not name or not url or kind not in ("rss", "reddit", "kev"):
            return jsonify({"error": "name, url and a valid kind (rss|reddit|kev) are required"}), 400
        conn = get_db()
        try:
            cur = conn.execute(
                "INSERT INTO sources (name, url, section, kind, weight, notes, created_at) VALUES (?,?,?,?,?,?,?)",
                (name[:100], url[:500], section[:30], kind, float(data.get("weight", 1.0)),
                 data.get("notes"), _now()))
            conn.commit()
        except sqlite3.IntegrityError:
            return jsonify({"error": "source with that url already exists"}), 409
        return jsonify({"ok": True, "id": cur.lastrowid}), 201

    @app.route("/api/sources/<int:sid>", methods=["PATCH"])
    @api_auth
    def api_source_patch(sid):
        data = request.get_json(silent=True) or {}
        allowed = {"name", "section", "weight", "enabled", "notes"}
        sets, args = [], []
        for k, v in data.items():
            if k in allowed:
                sets.append(f"{k}=?")
                args.append(v)
        if not sets:
            return jsonify({"error": "nothing to update"}), 400
        args.append(sid)
        conn = get_db()
        conn.execute(f"UPDATE sources SET {', '.join(sets)} WHERE id=?", args)
        conn.commit()
        return jsonify({"ok": True})

    @app.route("/api/candidates")
    @api_auth
    def api_candidates():
        conn = get_db()
        try:
            hours = int(request.args.get("hours", 30))
            per_source = int(request.args.get("per_source", 10))
            max_n = int(request.args.get("max", 350))
        except ValueError:
            return jsonify({"error": "bad numeric parameter"}), 400
        hours = max(6, min(hours, 96))
        per_source = max(1, min(per_source, 30))
        max_n = max(10, min(max_n, 500))
        section = request.args.get("section") or None
        for_date = request.args.get("for_date") or dbm.today_local()
        with_snippets = request.args.get("snippets", "0") in ("1", "true", "yes")
        with_links = request.args.get("links", "0") in ("1", "true", "yes")
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ")
        rows = conn.execute(
            """WITH ranked AS (
                 SELECT i.id, i.title, i.link, i.discussion_url, i.published_at, i.snippet,
                        i.score, i.num_comments, i.first_seen,
                        s.name AS source_name, s.section, s.kind, s.weight,
                        ROW_NUMBER() OVER (PARTITION BY i.source_id
                            ORDER BY COALESCE(i.published_at, i.first_seen) DESC) AS rn
                 FROM items i JOIN sources s ON s.id = i.source_id
                 WHERE s.enabled = 1
                   AND COALESCE(i.published_at, i.first_seen) >= ?
                   AND NOT EXISTS (
                       SELECT 1 FROM brief_items bi JOIN briefs b ON b.id = bi.brief_id
                       WHERE bi.item_id = i.id AND b.date != ?)
                   AND (? IS NULL OR s.section = ?)
               )
               SELECT * FROM ranked WHERE rn <= ?
               ORDER BY section, source_name, published_at DESC""",
            (cutoff, for_date, section, section, per_source)).fetchall()
        # keep links unique, then pick round-robin across sections so no section
        # is crowded out by the max_n cap
        buckets, seen_links = {}, set()
        for r in rows:
            key = _norm_link(r["link"])
            if key and key in seen_links:
                continue
            if key:
                seen_links.add(key)
            snip = (r["snippet"] or "").strip()
            if len(snip) > 200:
                snip = snip[:197].rstrip() + "…"
            entry = {
                "id": r["id"],
                "section": r["section"],
                "source": r["source_name"],
                "kind": r["kind"],
                "title": r["title"],
                "age_h": round(max(0, (datetime.now(timezone.utc) - (_parse_iso(r["published_at"]) or datetime.now(timezone.utc))).total_seconds()) / 3600, 1),
            }
            if r["score"] is not None:
                entry["score"] = r["score"]
                entry["comments"] = r["num_comments"]
            if with_links:
                entry["link"] = r["link"]
                entry["discussion"] = r["discussion_url"]
                entry["published"] = r["published_at"]
            if with_snippets:
                entry["snippet"] = snip[:160]
            buckets.setdefault(r["section"], []).append(entry)
        order = [s for s in SECTION_ORDER if s in buckets] + [s for s in buckets if s not in SECTION_ORDER]
        items, idx = [], {s: 0 for s in order}
        while len(items) < max_n and any(idx[s] < len(buckets[s]) for s in order):
            for s in order:
                if idx[s] < len(buckets[s]):
                    items.append(buckets[s][idx[s]])
                    idx[s] += 1
                    if len(items) >= max_n:
                        break
        counts = {}
        for s in order:
            cnt = {}
            for it in buckets[s]:
                cnt[it["source"]] = cnt.get(it["source"], 0) + 1
            counts[s] = {"items": len(buckets[s]), "sources": len(cnt)}
        return jsonify({"for_date": for_date, "window_hours": hours, "generated_at": _now(),
                        "counts": counts, "items": items})

    @app.route("/api/items")
    @api_auth
    def api_items_batch():
        """Look up several items at once: /api/items?ids=12,34,56 (full snippet for judging)."""
        raw = request.args.get("ids", "")
        try:
            ids = [int(x) for x in raw.split(",") if x.strip()][:60]
        except ValueError:
            return jsonify({"error": "ids must be comma-separated integers"}), 400
        if not ids:
            return jsonify({"error": "ids required"}), 400
        conn = get_db()
        rows = conn.execute(
            f"""SELECT i.*, s.name AS source_name, s.section, s.kind
                FROM items i JOIN sources s ON s.id = i.source_id
                WHERE i.id IN ({','.join('?' * len(ids))})""", ids).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["snippet"] = (d.get("snippet") or "")[:1200]
            d["age"] = _age(d.get("published_at"))
            out.append(d)
        return jsonify({"items": out})

    @app.route("/api/items/<int:iid>")
    @api_auth
    def api_item(iid):
        conn = get_db()
        r = conn.execute(
            """SELECT i.*, s.name AS source_name, s.section, s.kind
               FROM items i JOIN sources s ON s.id = i.source_id WHERE i.id=?""", (iid,)).fetchone()
        if not r:
            return jsonify({"error": "not found"}), 404
        d = dict(r)
        d["snippet"] = (d.get("snippet") or "")[:1500]
        d["age"] = _age(d.get("published_at"))
        return jsonify(d)

    @app.route("/api/taste", methods=["GET"])
    @api_auth
    def api_taste_get():
        conn = get_db()
        t = conn.execute("SELECT * FROM taste WHERE id=1").fetchone()
        return jsonify({"content": t["content"], "updated_at": t["updated_at"],
                        "updated_by": t["updated_by"]})

    @app.route("/api/taste", methods=["PUT"])
    @api_auth
    def api_taste_put():
        data = request.get_json(silent=True) or {}
        content = data.get("content")
        if not isinstance(content, str) or not content.strip():
            return jsonify({"error": "content is required"}), 400
        conn = get_db()
        now = _now()
        conn.execute("UPDATE taste SET content=?, updated_at=?, updated_by=? WHERE id=1",
                     (content, now, data.get("updated_by") or "agent"))
        conn.execute("INSERT INTO taste_history (content, note, created_at) VALUES (?,?,?)",
                     (content, (data.get("note") or "")[:500], now))
        conn.commit()
        return jsonify({"ok": True, "updated_at": now})

    @app.route("/api/taste/history")
    @api_auth
    def api_taste_history():
        conn = get_db()
        rows = conn.execute(
            "SELECT id, note, created_at, content FROM taste_history ORDER BY id DESC LIMIT 30").fetchall()
        return jsonify({"history": [dict(r) for r in rows]})

    @app.route("/api/feedback", methods=["GET"])
    @api_auth
    def api_feedback_get():
        conn = get_db()
        unprocessed = request.args.get("unprocessed", "1") not in ("0", "false", "no")
        try:
            limit = max(1, min(int(request.args.get("limit", 200)), 500))
        except ValueError:
            limit = 200
        since_id = request.args.get("since_id")
        return jsonify({"feedback": recent_feedback(conn, limit=limit, unprocessed=unprocessed,
                                                    since_id=int(since_id) if since_id else None)})

    @app.route("/api/feedback", methods=["POST"])
    @api_auth
    def api_feedback_post():
        data = request.get_json(silent=True) or {}
        kind = data.get("kind", "note")
        if kind not in ("sentiment", "volume", "note"):
            return jsonify({"error": "bad kind"}), 400
        conn = get_db()
        cur = conn.execute(
            "INSERT INTO feedback (brief_id, item_id, kind, value, note, created_at) VALUES (?,?,?,?,?,?)",
            (data.get("brief_id"), data.get("item_id"), kind, data.get("value"),
             (data.get("note") or "")[:2000] or None, _now()))
        conn.commit()
        return jsonify({"ok": True, "id": cur.lastrowid}), 201

    @app.route("/api/feedback/processed", methods=["POST"])
    @api_auth
    def api_feedback_processed():
        data = request.get_json(silent=True) or {}
        ids = data.get("ids")
        if not isinstance(ids, list) or not ids:
            return jsonify({"error": "ids list required"}), 400
        conn = get_db()
        now = _now()
        placeholders = ",".join("?" * len(ids))
        conn.execute(f"UPDATE feedback SET processed_at=? WHERE id IN ({placeholders}) AND processed_at IS NULL",
                     [now] + [int(i) for i in ids])
        conn.commit()
        return jsonify({"ok": True, "marked": len(ids)})

    @app.route("/api/briefs", methods=["GET"])
    @api_auth
    def api_briefs_list():
        conn = get_db()
        rows = conn.execute(
            """SELECT b.date, b.status, b.published_at, b.intro, COUNT(bi.id) AS n
               FROM briefs b LEFT JOIN brief_items bi ON bi.brief_id=b.id
               GROUP BY b.id ORDER BY b.date DESC LIMIT 90""").fetchall()
        return jsonify({"briefs": [{"date": r["date"], "status": r["status"],
                                    "published_at": r["published_at"], "items": r["n"]} for r in rows]})

    @app.route("/api/briefs/latest")
    @api_auth
    def api_brief_latest():
        conn = get_db()
        b = conn.execute("SELECT * FROM briefs WHERE status='ready' ORDER BY date DESC LIMIT 1").fetchone()
        if not b:
            return jsonify({"error": "no published brief yet"}), 404
        return jsonify(brief_payload(conn, b))

    @app.route("/api/briefs/<date>", methods=["GET"])
    @api_auth
    def api_brief_get(date):
        conn = get_db()
        b = conn.execute("SELECT * FROM briefs WHERE date=?", (date,)).fetchone()
        if not b:
            return jsonify({"error": "not found"}), 404
        return jsonify(brief_payload(conn, b))

    @app.route("/api/briefs", methods=["POST"])
    @api_auth
    def api_brief_post():
        data = request.get_json(silent=True) or {}
        date = data.get("date") or dbm.today_local()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            return jsonify({"error": "date must be YYYY-MM-DD"}), 400
        items = data.get("items")
        if not isinstance(items, list) or not (1 <= len(items) <= 40):
            return jsonify({"error": "items must be a list of 1-40 entries"}), 400
        publish = bool(data.get("publish", True))
        conn = get_db()
        clean, seen = [], set()
        for idx, it in enumerate(items, 1):
            try:
                iid = int(it["item_id"])
            except Exception:
                return jsonify({"error": f"item {idx}: bad item_id"}), 400
            summary = (it.get("summary") or "").strip()
            if not summary:
                return jsonify({"error": f"item {idx}: summary required"}), 400
            if iid in seen:
                return jsonify({"error": f"item {idx}: duplicate item_id {iid}"}), 400
            seen.add(iid)
            clean.append({
                "item_id": iid,
                "section": (it.get("section") or "").strip()[:30] or None,
                "summary": summary[:800],
                "why": (it.get("why") or "").strip()[:400] or None,
            })
        found = conn.execute(
            f"SELECT id FROM items WHERE id IN ({','.join('?' * len(clean))})",
            [c["item_id"] for c in clean]).fetchall()
        if len(found) != len(clean):
            missing = set(c["item_id"] for c in clean) - {r["id"] for r in found}
            return jsonify({"error": f"unknown item_id(s): {sorted(missing)}"}), 400
        used = conn.execute(
            f"""SELECT bi.item_id, b.date FROM brief_items bi JOIN briefs b ON b.id = bi.brief_id
                WHERE bi.item_id IN ({','.join('?' * len(clean))}) AND b.date != ?""",
            [c["item_id"] for c in clean] + [date]).fetchall()
        if used:
            return jsonify({"error": "item(s) already used in another brief",
                            "used": [dict(r) for r in used]}), 409
        b = conn.execute("SELECT * FROM briefs WHERE date=?", (date,)).fetchone()
        now = _now()
        if b:
            brief_id = b["id"]
            was_ready = b["status"] == "ready"
            conn.execute("UPDATE briefs SET intro=? WHERE id=?", (data.get("intro"), brief_id))
        else:
            was_ready = False
            cur = conn.execute(
                "INSERT INTO briefs (date, status, intro, created_at) VALUES (?, 'draft', ?, ?)",
                (date, data.get("intro"), now))
            brief_id = cur.lastrowid
        conn.execute("DELETE FROM brief_items WHERE brief_id=?", (brief_id,))
        for pos, c in enumerate(clean, 1):
            conn.execute(
                "INSERT INTO brief_items (brief_id, item_id, position, section, summary, why) VALUES (?,?,?,?,?,?)",
                (brief_id, c["item_id"], pos, c["section"], c["summary"], c["why"]))
        if publish:
            conn.execute("UPDATE briefs SET status='ready', published_at=? WHERE id=?", (now, brief_id))
        conn.commit()
        if publish and not was_ready:
            n = len(clean)
            _notify(f"Your daily news brief is ready ({n} items): {config.SITE_URL}/b/{date}")
        return jsonify({"ok": True, "id": brief_id, "date": date,
                        "status": "ready" if publish else "draft",
                        "items": len(clean), "url": f"{config.SITE_URL}/b/{date}"})

    @app.route("/api/briefs/<date>/publish", methods=["POST"])
    @api_auth
    def api_brief_publish(date):
        conn = get_db()
        b = conn.execute("SELECT * FROM briefs WHERE date=?", (date,)).fetchone()
        if not b:
            return jsonify({"error": "not found"}), 404
        n = conn.execute("SELECT COUNT(*) AS n FROM brief_items WHERE brief_id=?", (b["id"],)).fetchone()["n"]
        if n == 0:
            return jsonify({"error": "brief has no items"}), 400
        was_ready = b["status"] == "ready"
        conn.execute("UPDATE briefs SET status='ready', published_at=? WHERE id=?", (_now(), b["id"]))
        conn.commit()
        if not was_ready:
            _notify(f"Your daily news brief is ready ({n} items): {config.SITE_URL}/b/{date}")
        return jsonify({"ok": True, "url": f"{config.SITE_URL}/b/{date}", "items": n})

    return app
