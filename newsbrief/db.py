"""SQLite storage for news-brief."""
import sqlite3
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  url TEXT NOT NULL UNIQUE,
  section TEXT NOT NULL DEFAULT 'misc',
  kind TEXT NOT NULL DEFAULT 'rss',
  weight REAL NOT NULL DEFAULT 1.0,
  enabled INTEGER NOT NULL DEFAULT 1,
  notes TEXT,
  created_at TEXT NOT NULL,
  last_fetch TEXT,
  last_status TEXT,
  last_count INTEGER
);
CREATE TABLE IF NOT EXISTS items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id INTEGER NOT NULL REFERENCES sources(id),
  external_id TEXT NOT NULL,
  title TEXT NOT NULL,
  link TEXT,
  discussion_url TEXT,
  author TEXT,
  snippet TEXT,
  published_at TEXT,
  first_seen TEXT NOT NULL,
  score INTEGER,
  num_comments INTEGER,
  extra TEXT,
  UNIQUE(source_id, external_id)
);
CREATE INDEX IF NOT EXISTS items_published ON items(published_at);
CREATE INDEX IF NOT EXISTS items_source ON items(source_id);
CREATE TABLE IF NOT EXISTS briefs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL DEFAULT 'draft',
  intro TEXT,
  created_at TEXT NOT NULL,
  published_at TEXT
);
CREATE TABLE IF NOT EXISTS brief_items (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brief_id INTEGER NOT NULL REFERENCES briefs(id) ON DELETE CASCADE,
  item_id INTEGER NOT NULL REFERENCES items(id),
  position INTEGER NOT NULL,
  section TEXT,
  summary TEXT NOT NULL,
  why TEXT,
  UNIQUE(brief_id, item_id)
);
CREATE TABLE IF NOT EXISTS feedback (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  brief_id INTEGER,
  item_id INTEGER,
  kind TEXT NOT NULL,
  value TEXT,
  note TEXT,
  created_at TEXT NOT NULL,
  processed_at TEXT
);
CREATE TABLE IF NOT EXISTS taste (
  id INTEGER PRIMARY KEY CHECK (id = 1),
  content TEXT NOT NULL DEFAULT '',
  updated_at TEXT,
  updated_by TEXT
);
CREATE TABLE IF NOT EXISTS taste_history (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  content TEXT NOT NULL,
  note TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (key TEXT PRIMARY KEY, value TEXT);
"""

DEFAULT_TASTE = """# Taste profile

_This file is written and refined by the agent from Andrew's feedback. It is the
single source of truth for what belongs in his daily brief._

## Who this is for
Andrew — lives in Radford, Virginia (New River Valley / Southwest Virginia, USA).

## What he wants
- A wide net: world, US national, Virginia + New River Valley local news, tech,
  security/CVE bulletins, science, and self-hosting/homelab community picks.
- Real substance over clickbait, outrage bait, celebrity/entertainment gossip,
  routine sports scores, stock-price moves, and press-release rewrites.
- 1-2 sentence summaries that say what happened and why it matters — no hype.
- Mix it up: don't give 12 of one thing. Usually a handful of each of the main
  sections, with local/regional items given a real chance when something notable
  happens near him.

## Feedback log notes
- (nothing yet)
"""


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def today_local() -> str:
    return datetime.now(ZoneInfo(config.LOCAL_TZ)).strftime("%Y-%m-%d")


def connect(path=None) -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path or config.DB_PATH), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(path=None) -> sqlite3.Connection:
    conn = connect(path)
    conn.executescript(SCHEMA)
    cur = conn.execute("SELECT COUNT(*) AS n FROM taste")
    if cur.fetchone()["n"] == 0:
        now = utcnow()
        conn.execute(
            "INSERT INTO taste (id, content, updated_at, updated_by) VALUES (1, ?, ?, 'seed')",
            (DEFAULT_TASTE, now),
        )
        conn.execute(
            "INSERT INTO taste_history (content, note, created_at) VALUES (?, 'initial seed', ?)",
            (DEFAULT_TASTE, now),
        )
    conn.commit()
    return conn
