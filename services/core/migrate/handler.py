"""Applies db/migrations/*.sql in order, each in its own transaction, exactly once.

Runs inside the VPC (RDS is private), invoked by Terraform after deploy.
Event: {"action": "migrate"} (default) or {"action": "status"}.
"""

from __future__ import annotations

import json
import logging
import pathlib
import time

from shared import db

log = logging.getLogger()
log.setLevel(logging.INFO)

MIGRATIONS_DIR = pathlib.Path(__file__).parent / "migrations"


def _status() -> dict:
    tables = db.query(
        "SELECT table_name FROM information_schema.tables "
        "WHERE table_schema = 'public' ORDER BY table_name"
    )
    applied = db.query("SELECT version, applied_at::text FROM schema_migrations ORDER BY version")
    server = db.query("SELECT version() AS v, current_user AS u, inet_server_addr()::text AS addr")[0]
    return {"server": server, "applied": applied, "tables": [t["table_name"] for t in tables]}


def _migrate() -> list[str]:
    c = db.conn()
    c.run(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
    )
    done = {r[0] for r in c.run("SELECT version FROM schema_migrations")}
    newly_applied = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        version = path.stem
        if version in done:
            continue
        t0 = time.perf_counter()
        c.run("BEGIN")
        try:
            c.execute_simple(path.read_text())  # simple-query protocol: multi-statement scripts allowed
            c.run("INSERT INTO schema_migrations (version) VALUES (:v)", v=version)
            c.run("COMMIT")
        except Exception:
            c.run("ROLLBACK")
            log.exception("Migration %s failed", version)
            raise
        log.info(json.dumps({"migration": version, "ms": round((time.perf_counter() - t0) * 1000)}))
        newly_applied.append(version)
    return newly_applied


def handler(event, _context):
    action = (event or {}).get("action", "migrate")
    result: dict = {}
    if action == "migrate":
        result["newly_applied"] = _migrate()
    result.update(_status())
    return result
