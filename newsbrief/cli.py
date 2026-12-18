"""CLI helper: seed / collect / serve / token."""
import argparse
import sys

from . import config
from . import db as dbm


def cmd_seed(args):
    conn = dbm.init_db()
    from .seed import SEED_SOURCES
    added = 0
    for name, url, section, kind in SEED_SOURCES:
        cur = conn.execute(
            "INSERT OR IGNORE INTO sources (name, url, section, kind, created_at) VALUES (?,?,?,?,?)",
            (name, url, section, kind, dbm.utcnow()),
        )
        added += cur.rowcount
    conn.commit()
    total = conn.execute("SELECT COUNT(*) AS n FROM sources").fetchone()["n"]
    print(f"seeded: {added} new, {total} total sources")


def cmd_collect(args):
    conn = dbm.init_db()
    from .collect import collect_all
    results = collect_all(conn, only_id=args.source_id)
    ok = sum(1 for r in results if r.get("ok"))
    print(f"done: {ok}/{len(results)} sources ok")


def cmd_serve(args):
    from .server import create_app
    import waitress
    app = create_app()
    print(f"news-brief listening on http://{config.HOST}:{config.PORT}")
    waitress.serve(app, host=config.HOST, port=config.PORT, threads=8)


def cmd_stats(args):
    conn = dbm.init_db()
    for row in conn.execute(
        """SELECT s.section, COUNT(DISTINCT s.id) AS sources,
                  (SELECT COUNT(*) FROM items i JOIN sources s2 ON s2.id=i.source_id
                    WHERE s2.section=s.section AND i.published_at >= datetime('now','-1 day')) AS items_24h
           FROM sources s WHERE s.enabled=1 GROUP BY s.section ORDER BY s.section"""
    ):
        print(dict(row))


def main(argv=None):
    p = argparse.ArgumentParser(prog="nb", description="news-brief helper")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("seed").set_defaults(fn=cmd_seed)
    c = sub.add_parser("collect")
    c.add_argument("--source-id", type=int, default=None)
    c.set_defaults(fn=cmd_collect)
    sub.add_parser("serve").set_defaults(fn=cmd_serve)
    sub.add_parser("stats").set_defaults(fn=cmd_stats)
    args = p.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main(sys.argv[1:])
