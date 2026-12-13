"""Database layer (PostgreSQL via pg8000 or SQLite fallback) for Smart AR Portfolio System."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import ssl
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator
from urllib.parse import parse_qs, unquote, urlparse

from werkzeug.security import generate_password_hash

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "data", "smart_ar_portfolio.db")
SCHEMA_VERSION = "2026-12-13-v5"
_pg_local = threading.local()


def get_postgres_url() -> str:
    """Return configured PostgreSQL connection URL if set in environment."""
    for key in ("POSTGRES_URL", "DATABASE_URL", "POSTGRES_URL_NON_POOLING"):
        val = (os.environ.get(key) or "").strip()
        if val.startswith(("postgres://", "postgresql://")):
            return val
    return ""


def using_postgres() -> bool:
    """Return True when PostgreSQL is configured."""
    return bool(get_postgres_url())


def get_db_path() -> str:
    """Return the configured SQLite database file path."""
    if os.environ.get("DATABASE_PATH"):
        return os.environ["DATABASE_PATH"]
    if os.environ.get("VERCEL"):
        return "/tmp/smart_ar_portfolio.db"
    return DEFAULT_DB_PATH


class _PgCursorWrapper:
    """Wrap pg8000 cursor so rows behave like dicts / sqlite3.Row."""

    def __init__(self, cursor: Any) -> None:
        self._cur = cursor

    def _to_dict(self, row: tuple[Any, ...] | None) -> dict[str, Any] | None:
        if row is None:
            return None
        cols = [d[0] for d in (self._cur.description or [])]
        return dict(zip(cols, row))

    def fetchone(self) -> dict[str, Any] | None:
        return self._to_dict(self._cur.fetchone())

    def fetchall(self) -> list[dict[str, Any]]:
        rows = self._cur.fetchall()
        cols = [d[0] for d in (self._cur.description or [])]
        return [dict(zip(cols, r)) for r in rows]


class _PgConnectionWrapper:
    """Wrap pg8000 DB-API connection with `?` placeholder translation."""

    def __init__(self, raw_conn: Any, url: str) -> None:
        self._conn = raw_conn
        self.url = url
        self.is_postgres = True
        self.last_used = time.monotonic()

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()) -> _PgCursorWrapper:
        pg_sql = sql.replace("?", "%s")
        cur = self._conn.cursor()
        cur.execute(pg_sql, tuple(params))
        self.last_used = time.monotonic()
        return _PgCursorWrapper(cur)

    def commit(self) -> None:
        self._conn.commit()

    def rollback(self) -> None:
        self._conn.rollback()

    def close(self) -> None:
        self._conn.close()


def _open_pg_connection(url: str | None = None) -> _PgConnectionWrapper:
    """Connect to PostgreSQL using pure-Python pg8000."""
    import pg8000.dbapi

    pg_url = url or get_postgres_url()
    parsed = urlparse(pg_url)
    query = parse_qs(parsed.query)
    sslmode = (query.get("sslmode") or [""])[0].lower()
    use_ssl = sslmode != "disable" and parsed.hostname not in {"localhost", "127.0.0.1"}
    ssl_ctx = ssl.create_default_context() if use_ssl else None

    raw = pg8000.dbapi.connect(
        user=unquote(parsed.username or ""),
        password=unquote(parsed.password or ""),
        host=parsed.hostname or "localhost",
        port=parsed.port or 5432,
        database=(parsed.path or "/postgres").lstrip("/"),
        ssl_context=ssl_ctx,
        timeout=10,
    )
    return _PgConnectionWrapper(raw, pg_url)


def _get_pg_connection() -> _PgConnectionWrapper:
    """Reuse thread-local PostgreSQL connection to avoid repeated TLS/auth handshakes."""
    url = get_postgres_url()
    cached = getattr(_pg_local, "pg_conn", None)
    if cached is not None and cached.url == url:
        if time.monotonic() - cached.last_used <= 20.0:
            return cached
        try:
            cur = cached._conn.cursor()
            cur.execute("SELECT 1")
            cur.fetchone()
            cached._conn.commit()
            cached.last_used = time.monotonic()
            return cached
        except Exception:
            try:
                cached._conn.close()
            except Exception:
                pass
            _pg_local.pg_conn = None

    fresh = _open_pg_connection(url)
    _pg_local.pg_conn = fresh
    return fresh


@contextmanager
def get_connection() -> Iterator[Any]:
    """Yield a pooled PostgreSQL connection (thread-local) or an isolated SQLite connection."""
    if using_postgres():
        conn = _get_pg_connection()
        try:
            yield conn
            conn.commit()
            conn.last_used = time.monotonic()
        except Exception:
            try:
                conn.rollback()
            except Exception:
                _pg_local.pg_conn = None
                try:
                    conn.close()
                except Exception:
                    pass
            raise
    else:
        db_path = get_db_path()
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        conn = sqlite3.connect(db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def insert_returning_id(conn: Any, sql: str, params: tuple[Any, ...]) -> int:
    """Execute an INSERT statement and return the newly generated row ID."""
    if getattr(conn, "is_postgres", False):
        row = conn.execute(f"{sql} RETURNING id", params).fetchone()
        return int(row["id"])
    cur = conn.execute(sql, params)
    return int(cur.lastrowid)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def _safe_json_list(raw: str | None) -> list[Any]:
    try:
        parsed = json.loads(raw or "[]")
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def serialize_card(row: Any, include_private: bool = True) -> dict[str, Any] | None:
    """Convert a card database row to a JSON-serializable dictionary."""
    if row is None:
        return None

    portfolio = _safe_json_list(row["portfolio_json"])
    skills = _safe_json_list(row["skills_json"] if "skills_json" in row.keys() else "[]")
    is_protected = bool(row["passcode_hash"]) if "passcode_hash" in row.keys() else False

    if not include_private:
        return {
            "id": row["id"],
            "card_id": row["card_id"],
            "user_id": row["user_id"],
            "name": row["name"],
            "designation": row["designation"],
            "company": row["company"],
            "phone": "",
            "email": "",
            "website": "",
            "location": "",
            "linkedin": "",
            "github": "",
            "instagram": "",
            "bio": "",
            "skills": [],
            "resume_url": "",
            "resume_summary": "",
            "avatar_url": "",
            "video_url": "",
            "model_preset": row["model_preset"] if "model_preset" in row.keys() else "polyhedron",
            "portfolio": [],
            "template": row["template"],
            "is_public": bool(row["is_public"]),
            "is_protected": is_protected,
            "locked": True,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    return {
        "id": row["id"],
        "card_id": row["card_id"],
        "user_id": row["user_id"],
        "name": row["name"],
        "designation": row["designation"],
        "company": row["company"],
        "phone": row["phone"],
        "email": row["email"],
        "website": row["website"],
        "location": row["location"],
        "linkedin": row["linkedin"],
        "github": row["github"],
        "instagram": row["instagram"],
        "bio": row["bio"],
        "skills": skills,
        "resume_url": row["resume_url"] if "resume_url" in row.keys() else "",
        "resume_summary": row["resume_summary"] if "resume_summary" in row.keys() else "",
        "avatar_url": row["avatar_url"],
        "video_url": row["video_url"],
        "model_preset": row["model_preset"] if "model_preset" in row.keys() else "polyhedron",
        "portfolio": portfolio,
        "template": row["template"],
        "is_public": bool(row["is_public"]),
        "is_protected": is_protected,
        "locked": False,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def generate_next_card_id(conn: Any) -> str:
    """Generate the next sequential card identifier (e.g. AR105)."""
    rows = conn.execute("SELECT card_id FROM cards").fetchall()
    max_num = 100
    for r in rows:
        match = re.fullmatch(r"AR(\d+)", str(r["card_id"]).upper())
        if match:
            max_num = max(max_num, int(match.group(1)))
    return f"AR{max_num + 1}"


def get_admin_emails() -> set[str]:
    """Return lowercase admin/developer emails configured via ADMIN_EMAILS env var."""
    raw = os.environ.get("ADMIN_EMAILS", "ssahana932005@gmail.com")
    emails = {e.strip().lower() for e in raw.split(",") if e.strip()}
    emails.add("ssahana932005@gmail.com")
    return emails


def init_db() -> None:
    """Create database tables, indexes, and initial Admin seed record (fast-pathed when current)."""
    pk_col = "SERIAL PRIMARY KEY" if using_postgres() else "INTEGER PRIMARY KEY AUTOINCREMENT"
    schema_key = f"{SCHEMA_VERSION}:{','.join(sorted(get_admin_emails()))}"
    with get_connection() as conn:
        if os.environ.get("FORCE_DB_MIGRATION") != "1":
            try:
                meta = conn.execute(
                    "SELECT value FROM app_meta WHERE key = ?", ("schema_version",)
                ).fetchone()
                if meta and meta["value"] == schema_key:
                    return
            except Exception:
                conn.rollback()

        statements = [
            """
            CREATE TABLE IF NOT EXISTS app_meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS users (
                id {pk_col},
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'user',
                failed_login_attempts INTEGER NOT NULL DEFAULT 0,
                locked_until TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """,
            f"""
            CREATE TABLE IF NOT EXISTS password_reset_codes (
                id {pk_col},
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                email TEXT NOT NULL,
                code_hash TEXT NOT NULL,
                attempts INTEGER NOT NULL DEFAULT 0,
                expires_at TEXT NOT NULL,
                used INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_reset_codes_email ON password_reset_codes(email)",
            f"""
            CREATE TABLE IF NOT EXISTS cards (
                id {pk_col},
                card_id TEXT UNIQUE NOT NULL,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                designation TEXT DEFAULT '',
                company TEXT DEFAULT '',
                phone TEXT DEFAULT '',
                email TEXT DEFAULT '',
                website TEXT DEFAULT '',
                location TEXT DEFAULT '',
                linkedin TEXT DEFAULT '',
                github TEXT DEFAULT '',
                instagram TEXT DEFAULT '',
                bio TEXT DEFAULT '',
                skills_json TEXT DEFAULT '[]',
                resume_url TEXT DEFAULT '',
                resume_summary TEXT DEFAULT '',
                avatar_url TEXT DEFAULT '',
                video_url TEXT DEFAULT '',
                model_preset TEXT DEFAULT 'polyhedron',
                portfolio_json TEXT DEFAULT '[]',
                template TEXT DEFAULT 'cyber-dark',
                is_public INTEGER DEFAULT 1,
                passcode_hash TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_cards_card_id ON cards(card_id)",
            "CREATE INDEX IF NOT EXISTS idx_cards_user_id ON cards(user_id)",
            f"""
            CREATE TABLE IF NOT EXISTS analytics_events (
                id {pk_col},
                card_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                source TEXT DEFAULT 'direct',
                created_at TEXT NOT NULL
            )
            """,
            "CREATE INDEX IF NOT EXISTS idx_analytics_card_id ON analytics_events(card_id)",
        ]
        for stmt in statements:
            conn.execute(stmt)

        if getattr(conn, "is_postgres", False):
            conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'user'")
            conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_login_attempts INTEGER NOT NULL DEFAULT 0")
            conn.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until TEXT NOT NULL DEFAULT ''")
        else:
            ucols = {r["name"] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "role" not in ucols:
                conn.execute("ALTER TABLE users ADD COLUMN role TEXT NOT NULL DEFAULT 'user'")
            if "failed_login_attempts" not in ucols:
                conn.execute("ALTER TABLE users ADD COLUMN failed_login_attempts INTEGER NOT NULL DEFAULT 0")
            if "locked_until" not in ucols:
                conn.execute("ALTER TABLE users ADD COLUMN locked_until TEXT NOT NULL DEFAULT ''")

        existing_users = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        if existing_users == 0:
            _seed_demo_data(conn)

        # Remove extra seeded team member accounts/cards while preserving Admin (S Sahana / AR101)
        for rem_email in ("harsha@pesce.example", "keerthana@pesce.example", "sanjana@pesce.example"):
            conn.execute("DELETE FROM users WHERE LOWER(email) = ?", (rem_email,))
        conn.execute(
            "DELETE FROM analytics_events WHERE card_id IN ('AR102', 'AR103', 'AR104') AND card_id NOT IN (SELECT card_id FROM cards)"
        )

        # Promote ssahana932005@gmail.com as the sole Admin, preserve AR101 ownership, and remove legacy demo admin(s)
        real_admin = conn.execute(
            "SELECT id, name FROM users WHERE LOWER(email) = ?", ("ssahana932005@gmail.com",)
        ).fetchone()
        if real_admin:
            conn.execute(
                """
                UPDATE cards
                SET user_id = ?,
                    name = CASE WHEN LOWER(email) IN ('sahana@smartar.app', 'sahana@pesce.example') THEN ? ELSE name END,
                    email = CASE WHEN LOWER(email) IN ('sahana@smartar.app', 'sahana@pesce.example') THEN 'ssahana932005@gmail.com' ELSE email END
                WHERE card_id = 'AR101'
                  AND user_id IN (SELECT id FROM users WHERE LOWER(email) IN ('sahana@smartar.app', 'sahana@pesce.example'))
                """,
                (int(real_admin["id"]), real_admin["name"]),
            )
            for old_admin in ("sahana@smartar.app", "sahana@pesce.example"):
                conn.execute("DELETE FROM users WHERE LOWER(email) = ?", (old_admin,))
        else:
            conn.execute(
                "UPDATE users SET email = 'ssahana932005@gmail.com', name = 'Sahana', role = 'admin' WHERE LOWER(email) IN ('sahana@smartar.app', 'sahana@pesce.example')"
            )
            conn.execute(
                "UPDATE cards SET name = 'Sahana', email = 'ssahana932005@gmail.com' WHERE card_id = 'AR101' AND LOWER(email) IN ('sahana@smartar.app', 'sahana@pesce.example')"
            )

        conn.execute(
            """
            UPDATE cards
            SET designation = CASE WHEN designation LIKE '%7th Sem%' OR designation LIKE '%CS&E%' THEN 'AR Systems & Full-Stack Lead' ELSE designation END,
                company = CASE WHEN LOWER(company) LIKE '%pesce%' THEN 'Smart AR Studio' ELSE company END,
                location = CASE WHEN LOWER(location) LIKE '%mandya%' THEN 'Bengaluru, India' ELSE location END,
                resume_summary = CASE WHEN LOWER(resume_summary) LIKE '%pesce%' OR resume_summary LIKE '%7th Semester%' THEN 'Full-Stack & Augmented Reality Developer. Focus: Augmented Reality, Cloud APIs, and Applied ML.' ELSE resume_summary END
            WHERE card_id = 'AR101'
            """
        )

        for admin_email in get_admin_emails():
            conn.execute("UPDATE users SET role = 'admin' WHERE LOWER(email) = ?", (admin_email,))

        conn.execute(
            """
            INSERT INTO app_meta (key, value) VALUES (?, ?)
            ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value
            """,
            ("schema_version", schema_key),
        )


def _seed_demo_data(conn: Any) -> None:
    """Populate the initial Admin/Developer profile (Sahana / AR101)."""
    now = utc_now_iso()
    default_pw = os.environ.get("DEFAULT_ADMIN_PASSWORD", "sahana123")
    team_accounts = [
        ("AR101", "Sahana", "ssahana932005@gmail.com", default_pw, "admin"),
    ]
    owner_ids: dict[str, int] = {}
    for card_id, name, email, pw, role in team_accounts:
        existing = conn.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone()
        if existing:
            owner_ids[card_id] = int(existing["id"])
        else:
            owner_ids[card_id] = insert_returning_id(
                conn,
                "INSERT INTO users (name, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, ?)",
                (name, email, generate_password_hash(pw), role, now),
            )

    demo_cards = [
        {
            "card_id": "AR101",
            "name": "Sahana",
            "designation": "AR Systems & Full-Stack Lead",
            "company": "Smart AR Studio",
            "phone": "+91 90000 10001",
            "email": "ssahana932005@gmail.com",
            "website": "https://github.com",
            "location": "Bengaluru, India",
            "linkedin": "https://www.linkedin.com",
            "github": "https://github.com",
            "instagram": "",
            "bio": "Designing marker-based AR portfolio workflows, Python/Flask APIs, and interactive spatial interfaces.",
            "skills": ["Unity 3D", "Vuforia SDK", "C#", "Python Flask", "HTML5/CSS3/JS", "Data Science"],
            "resume_url": "",
            "resume_summary": "Full-Stack & Augmented Reality Developer. Focus: Augmented Reality, Cloud APIs, and Applied ML.",
            "model_preset": "polyhedron",
            "portfolio": [
                {
                    "title": "Smart AR-Based Interactive Business Card",
                    "description": "Marker-based AR & WebAR portfolio system uniting profile, skills, projects, resume, and virtual buttons.",
                    "tech": "Unity 3D, Vuforia, Flask, WebAR",
                    "url": "https://github.com",
                },
                {
                    "title": "Banking Fraud Detection Pipeline",
                    "description": "Supervised anomaly scoring workflow for real-time financial transaction monitoring.",
                    "tech": "Python, Scikit-Learn, Pandas",
                    "url": "https://github.com",
                },
            ],
            "template": "cyber-dark",
        },
    ]

    demo_pass_hash = generate_password_hash("1234")
    for card in demo_cards:
        exists = conn.execute("SELECT id FROM cards WHERE card_id = ?", (card["card_id"],)).fetchone()
        if exists:
            continue
        conn.execute(
            """
            INSERT INTO cards (
                card_id, user_id, name, designation, company, phone, email,
                website, location, linkedin, github, instagram, bio,
                skills_json, resume_url, resume_summary, avatar_url, video_url,
                model_preset, portfolio_json, template, is_public,
                passcode_hash, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', ?, ?, ?, 1, ?, ?, ?)
            """,
            (
                card["card_id"],
                owner_ids[card["card_id"]],
                card["name"],
                card["designation"],
                card["company"],
                card["phone"],
                card["email"],
                card["website"],
                card["location"],
                card["linkedin"],
                card["github"],
                card["instagram"],
                card["bio"],
                json.dumps(card["skills"]),
                card["resume_url"],
                card["resume_summary"],
                card["model_preset"],
                json.dumps(card["portfolio"]),
                card["template"],
                demo_pass_hash,
                now,
                now,
            ),
        )

    base_time = datetime.now(timezone.utc)
    seed_events = [
        ("AR101", "scan", "ar_camera", 14),
        ("AR101", "click_skills", "ar_camera", 7),
        ("AR101", "click_projects", "qr", 6),
        ("AR101", "click_resume", "direct", 5),
    ]
    for card_id, ev_type, source, count in seed_events:
        for i in range(count):
            ts = (base_time - timedelta(hours=(i * 2 + 1))).isoformat()
            conn.execute(
                "INSERT INTO analytics_events (card_id, event_type, source, created_at) VALUES (?, ?, ?, ?)",
                (card_id, ev_type, source, ts),
            )
    conn.commit()
