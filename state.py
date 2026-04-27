"""
SQLite state layer.

Why SQLite: the orchestrator must survive laptop reboots, mid-build crashes,
and rate-limit pauses. Every meaningful step writes to disk so we can resume
exactly where we left off. SQLite is zero-ops, ACID, and the whole DB is a
single file at data/autodev.db that the user can inspect with any browser.

Schema:
- trends: candidate topics scraped from external sources, scored, marked used.
- projects: one row per project we are/were building.
- milestones: ordered chunks of work within a project — each becomes one commit.
- claude_calls: every invocation of `claude -p`, used for rate-limit accounting.
- log: free-form text log so the user can `sqlite3 autodev.db "select * from log"`.
"""
from __future__ import annotations

import shutil
import sqlite3
import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from config import BASE_DIR, DATA_DIR, DB_PATH, LOCAL_HOME, WORKSPACE_DIR


SCHEMA = """
CREATE TABLE IF NOT EXISTS trends (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    source       TEXT NOT NULL,
    title        TEXT NOT NULL,
    url          TEXT,
    summary      TEXT,
    score        REAL DEFAULT 0,
    raw          TEXT,
    seen_at      TEXT NOT NULL,
    used         INTEGER DEFAULT 0,
    UNIQUE(source, url)
);

CREATE TABLE IF NOT EXISTS projects (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    slug            TEXT UNIQUE NOT NULL,
    title           TEXT NOT NULL,
    description     TEXT,
    spec            TEXT,
    trend_id        INTEGER,
    status          TEXT NOT NULL,
    repo_url        TEXT,
    workspace_path  TEXT,
    created_at      TEXT NOT NULL,
    completed_at    TEXT,
    FOREIGN KEY (trend_id) REFERENCES trends(id)
);

CREATE TABLE IF NOT EXISTS milestones (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id          INTEGER NOT NULL,
    seq                 INTEGER NOT NULL,
    title               TEXT NOT NULL,
    description         TEXT,
    status              TEXT NOT NULL,
    commit_sha          TEXT,
    commit_message      TEXT,
    branch_name         TEXT,
    pr_number           INTEGER,
    pr_url              TEXT,
    pr_opened_at        TEXT,
    merge_scheduled_at  TEXT,
    merged_at           TEXT,
    built_at            TEXT,
    committed_at        TEXT,
    FOREIGN KEY (project_id) REFERENCES projects(id),
    UNIQUE(project_id, seq)
);

CREATE TABLE IF NOT EXISTS claude_calls (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    component   TEXT NOT NULL,
    model       TEXT,
    duration_s  REAL,
    ok          INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    level       TEXT NOT NULL,
    component   TEXT NOT NULL,
    message     TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_trends_used ON trends(used);
CREATE INDEX IF NOT EXISTS idx_projects_status ON projects(status);
CREATE INDEX IF NOT EXISTS idx_milestones_project ON milestones(project_id, seq);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def connect():
    """Single connection per call. Cheap on SQLite; keeps things obviously thread-safe."""
    con = sqlite3.connect(DB_PATH, isolation_level=None)  # autocommit; we manage TXs explicitly
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")  # better behavior under crashes
    con.execute("PRAGMA foreign_keys=ON")
    try:
        yield con
    finally:
        con.close()


_MIGRATIONS = [
    # Add PR fields to milestones if missing (SQLite has no IF NOT EXISTS for
    # ALTER TABLE ADD COLUMN, so we try-and-ignore the error).
    "ALTER TABLE milestones ADD COLUMN branch_name TEXT",
    "ALTER TABLE milestones ADD COLUMN pr_number INTEGER",
    "ALTER TABLE milestones ADD COLUMN pr_url TEXT",
    "ALTER TABLE milestones ADD COLUMN pr_opened_at TEXT",
    "ALTER TABLE milestones ADD COLUMN merge_scheduled_at TEXT",
    "ALTER TABLE milestones ADD COLUMN merged_at TEXT",
    "ALTER TABLE milestones ADD COLUMN attempt_count INTEGER DEFAULT 0",
    "ALTER TABLE milestones ADD COLUMN last_error TEXT",
]


def _migrate_from_onedrive() -> None:
    """
    One-time migration: move DB and workspace dirs out of OneDrive
    (autodev/data/, autodev/workspace/) to a local-only path
    (LOCAL_HOME/data/, LOCAL_HOME/workspace/). OneDrive sync conflicts
    corrupt SQLite WAL files and .git internals over time.

    Idempotent — once DB_PATH exists at the new location, this is a no-op.
    """
    OLD_DATA = BASE_DIR / "data"
    OLD_WORKSPACE = BASE_DIR / "workspace"
    OLD_DB = OLD_DATA / "autodev.db"

    if DB_PATH.exists():
        return  # already migrated
    if not OLD_DB.exists():
        return  # fresh install — nothing to move

    print(f"[migration] moving DB + workspaces off OneDrive into {LOCAL_HOME}")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    WORKSPACE_DIR.mkdir(parents=True, exist_ok=True)

    # Copy DB + WAL files. We copy (not move) so the OneDrive copy survives
    # as a belt-and-suspenders backup until the user manually deletes it.
    shutil.copy2(OLD_DB, DB_PATH)
    for ext in ("-wal", "-shm"):
        f = OLD_DATA / f"autodev.db{ext}"
        if f.exists():
            try:
                shutil.copy2(f, DATA_DIR / f"autodev.db{ext}")
            except Exception as e:
                print(f"[migration] couldn't copy {f.name}: {e}")

    # Move workspace dirs (move, not copy — git repos shouldn't keep a
    # synced clone; that was the whole problem).
    if OLD_WORKSPACE.exists():
        for slug_dir in OLD_WORKSPACE.iterdir():
            if not slug_dir.is_dir():
                continue
            new_path = WORKSPACE_DIR / slug_dir.name
            if new_path.exists():
                continue
            try:
                shutil.move(str(slug_dir), str(new_path))
                print(f"[migration]   moved workspace: {slug_dir.name}")
            except Exception as e:
                print(f"[migration]   workspace {slug_dir.name} move failed: {e}")

    # Rewrite workspace_path entries in the migrated DB.
    con = sqlite3.connect(str(DB_PATH))
    try:
        con.execute(
            "UPDATE projects SET workspace_path = REPLACE(workspace_path, ?, ?)",
            (str(OLD_WORKSPACE).replace("\\", "/"), str(WORKSPACE_DIR).replace("\\", "/")),
        )
        # Also handle Windows backslash variant.
        con.execute(
            "UPDATE projects SET workspace_path = REPLACE(workspace_path, ?, ?)",
            (str(OLD_WORKSPACE), str(WORKSPACE_DIR)),
        )
        con.commit()
    finally:
        con.close()

    # Leave a marker so the user can find / clean up the OneDrive copies.
    try:
        (OLD_DATA / "_MIGRATED.txt").write_text(
            f"This directory was migrated to:\n  {DATA_DIR}\n"
            f"You can delete the old autodev/data/ and autodev/workspace/\n"
            f"directories on OneDrive after verifying the agent runs OK.\n",
            encoding="utf-8",
        )
    except Exception:
        pass
    print("[migration] done")


def init_db() -> None:
    _migrate_from_onedrive()
    with connect() as con:
        con.executescript(SCHEMA)
        for stmt in _MIGRATIONS:
            try:
                con.execute(stmt)
            except sqlite3.OperationalError:
                pass  # already applied


# --- Logging --------------------------------------------------------------- #

def log(level: str, component: str, message: str) -> None:
    """Persistent log. Mirrored to stdout so the user sees it live."""
    with connect() as con:
        con.execute(
            "INSERT INTO log(ts, level, component, message) VALUES (?, ?, ?, ?)",
            (_now(), level, component, message),
        )
    print(f"[{level}] {component}: {message}", flush=True)


# --- Trends ---------------------------------------------------------------- #

def insert_trend(source: str, title: str, url: str, summary: str, score: float, raw: dict) -> bool:
    """Returns True if newly inserted, False if already known."""
    try:
        with connect() as con:
            con.execute(
                "INSERT INTO trends(source, title, url, summary, score, raw, seen_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (source, title, url, summary, score, json.dumps(raw), _now()),
            )
        return True
    except sqlite3.IntegrityError:
        return False


def unused_trends(limit: int = 20) -> list[sqlite3.Row]:
    with connect() as con:
        return list(con.execute(
            "SELECT * FROM trends WHERE used = 0 ORDER BY score DESC, seen_at DESC LIMIT ?",
            (limit,),
        ))


def mark_trend_used(trend_id: int) -> None:
    with connect() as con:
        con.execute("UPDATE trends SET used = 1 WHERE id = ?", (trend_id,))


# --- Projects -------------------------------------------------------------- #

def create_project(slug: str, title: str, description: str, spec: str,
                   trend_id: int | None, workspace_path: str) -> int:
    with connect() as con:
        cur = con.execute(
            "INSERT INTO projects(slug, title, description, spec, trend_id, status, "
            "workspace_path, created_at) VALUES (?, ?, ?, ?, ?, 'planned', ?, ?)",
            (slug, title, description, spec, trend_id, workspace_path, _now()),
        )
        return cur.lastrowid


def update_project(project_id: int, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with connect() as con:
        con.execute(f"UPDATE projects SET {cols} WHERE id = ?",
                    (*fields.values(), project_id))


def active_project() -> sqlite3.Row | None:
    """Project currently being built. Status in (planned, building)."""
    with connect() as con:
        return con.execute(
            "SELECT * FROM projects WHERE status IN ('planned', 'building') "
            "ORDER BY created_at DESC LIMIT 1"
        ).fetchone()


def get_project(project_id: int) -> sqlite3.Row | None:
    with connect() as con:
        return con.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()


def projects_completed_since(when: datetime) -> int:
    with connect() as con:
        row = con.execute(
            "SELECT COUNT(*) AS n FROM projects WHERE status = 'done' AND completed_at >= ?",
            (when.isoformat(),),
        ).fetchone()
        return row["n"]


# --- Milestones ------------------------------------------------------------ #

def add_milestones(project_id: int, items: Iterable[tuple[int, str, str]]) -> None:
    """items = [(seq, title, description), ...]"""
    with connect() as con:
        con.executemany(
            "INSERT INTO milestones(project_id, seq, title, description, status) "
            "VALUES (?, ?, ?, ?, 'pending')",
            [(project_id, seq, title, desc) for seq, title, desc in items],
        )


def next_pending_milestone(project_id: int) -> sqlite3.Row | None:
    with connect() as con:
        return con.execute(
            "SELECT * FROM milestones WHERE project_id = ? AND status = 'pending' "
            "ORDER BY seq LIMIT 1",
            (project_id,),
        ).fetchone()


def update_milestone(milestone_id: int, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    with connect() as con:
        con.execute(f"UPDATE milestones SET {cols} WHERE id = ?",
                    (*fields.values(), milestone_id))


def project_milestones(project_id: int) -> list[sqlite3.Row]:
    with connect() as con:
        return list(con.execute(
            "SELECT * FROM milestones WHERE project_id = ? ORDER BY seq",
            (project_id,),
        ))


def last_committed_at(project_id: int) -> datetime | None:
    """Most recent PUBLIC-VISIBLE event for the project — either a direct main
    commit or a PR merge. Used to enforce min-gap pacing."""
    with connect() as con:
        row = con.execute(
            "SELECT MAX(COALESCE(merged_at, committed_at)) AS ts FROM milestones "
            "WHERE project_id = ? AND status IN ('committed', 'merged', 'pr_opened')",
            (project_id,),
        ).fetchone()
    if row and row["ts"]:
        return datetime.fromisoformat(row["ts"])
    return None


def commits_today(project_id: int) -> int:
    """Public-visible commits in the last 24h for this project. Counts both
    direct main commits (status=committed) and merged PRs (status=merged)."""
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    with connect() as con:
        row = con.execute(
            "SELECT COUNT(*) AS n FROM milestones WHERE project_id = ? "
            "AND ((status = 'committed' AND committed_at >= ?) OR "
            "     (status = 'merged'    AND merged_at    >= ?))",
            (project_id, cutoff, cutoff),
        ).fetchone()
        return row["n"]


def milestones_awaiting_merge() -> list[sqlite3.Row]:
    """Milestones with an open PR whose scheduled merge time has arrived."""
    now_iso = datetime.now(timezone.utc).isoformat()
    with connect() as con:
        return list(con.execute(
            "SELECT * FROM milestones WHERE status = 'pr_opened' "
            "AND merge_scheduled_at IS NOT NULL AND merge_scheduled_at <= ?",
            (now_iso,),
        ))


# --- Claude rate-limit tracking ------------------------------------------- #

def record_claude_call(component: str, model: str, duration_s: float, ok: bool) -> None:
    with connect() as con:
        con.execute(
            "INSERT INTO claude_calls(ts, component, model, duration_s, ok) "
            "VALUES (?, ?, ?, ?, ?)",
            (_now(), component, model, duration_s, 1 if ok else 0),
        )


def claude_calls_in_window(hours: int = 5) -> int:
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    with connect() as con:
        row = con.execute(
            "SELECT COUNT(*) AS n FROM claude_calls WHERE ts >= ?",
            (cutoff,),
        ).fetchone()
        return row["n"]
