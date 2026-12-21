"""All SQLite access for Phrasia lives here."""
from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

from backend.config import DATA_DIR, DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    source_type TEXT NOT NULL DEFAULT 'pasted',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    owner_id TEXT NOT NULL DEFAULT 'local-user'
);

CREATE TABLE IF NOT EXISTS versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    version_type TEXT NOT NULL,
    content TEXT NOT NULL,
    word_count INTEGER NOT NULL,
    char_count INTEGER NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reference_documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    word_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    owner_id TEXT NOT NULL DEFAULT 'local-user'
);

CREATE TABLE IF NOT EXISTS analyses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    input_excerpt TEXT NOT NULL,
    result_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS example_pairs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tone TEXT NOT NULL,
    strength TEXT NOT NULL,
    operation TEXT NOT NULL DEFAULT '',
    source_text TEXT NOT NULL,
    rewritten_text TEXT NOT NULL,
    score_before REAL NOT NULL DEFAULT 0,
    score_after REAL NOT NULL DEFAULT 0,
    rating INTEGER NOT NULL DEFAULT 1,
    embedding TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_example_pairs_lookup
    ON example_pairs (tone, strength, operation, rating);

CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version_id INTEGER,
    sentence_idx INTEGER,
    operation TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    source_text TEXT NOT NULL DEFAULT '',
    final_text TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS assets (
    name TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    json TEXT NOT NULL,
    loaded_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS calibration_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    detector_name TEXT NOT NULL,
    external_percent REAL NOT NULL,
    flagged_sentences TEXT NOT NULL DEFAULT '[]',
    proxy_score REAL NOT NULL,
    feature_snapshot TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rule_stats (
    rule_id TEXT PRIMARY KEY,
    accepted INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_queue (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'queued',
    stage TEXT NOT NULL DEFAULT 'queued',
    current INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    message TEXT NOT NULL DEFAULT 'Waiting to start',
    payload TEXT NOT NULL DEFAULT '{}',
    partial_text TEXT NOT NULL DEFAULT '',
    result TEXT,
    error TEXT,
    code TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    max_attempts INTEGER NOT NULL DEFAULT 3,
    idempotency_key TEXT,
    owner_id TEXT NOT NULL DEFAULT 'local-user',
    cancel_requested INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_job_idempotency
    ON job_queue (owner_id, idempotency_key)
    WHERE idempotency_key IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_job_status
    ON job_queue (status, created_at);

CREATE TABLE IF NOT EXISTS job_events (
    job_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    type TEXT NOT NULL,
    data TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (job_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_job_events_job
    ON job_events (job_id, seq);

CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    email TEXT,
    password_hash TEXT,
    auth_provider TEXT NOT NULL DEFAULT 'password',
    external_sub TEXT,
    display_name TEXT NOT NULL DEFAULT '',
    plan TEXT NOT NULL DEFAULT 'free',
    is_admin INTEGER NOT NULL DEFAULT 0,
    training_consent INTEGER NOT NULL DEFAULT 0,
    settings_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email
    ON users (lower(email)) WHERE email IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_users_external
    ON users (auth_provider, external_sub) WHERE external_sub IS NOT NULL;

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    refresh_hash TEXT NOT NULL UNIQUE,
    expires_at REAL NOT NULL,
    revoked INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    last_used_at REAL
);

CREATE TABLE IF NOT EXISTS subscriptions (
    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    provider TEXT NOT NULL DEFAULT 'stripe',
    customer_id TEXT NOT NULL DEFAULT '',
    subscription_id TEXT NOT NULL DEFAULT '',
    price_id TEXT NOT NULL DEFAULT '',
    plan TEXT NOT NULL DEFAULT 'free',
    status TEXT NOT NULL DEFAULT 'free',
    current_period_end REAL,
    dunning_started_at REAL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS webhook_events (
    provider TEXT NOT NULL,
    event_id TEXT NOT NULL,
    event_type TEXT NOT NULL DEFAULT '',
    payload_hash TEXT NOT NULL DEFAULT '',
    processed_at REAL NOT NULL,
    PRIMARY KEY (provider, event_id)
);

CREATE TABLE IF NOT EXISTS usage_counters (
    user_id TEXT NOT NULL,
    metric TEXT NOT NULL DEFAULT 'words',
    period_key TEXT NOT NULL,
    used INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, metric, period_key)
);

CREATE TABLE IF NOT EXISTS rate_limits (
    limit_key TEXT PRIMARY KEY,
    window_start INTEGER NOT NULL,
    hits INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    actor_user_id TEXT NOT NULL DEFAULT '',
    ip_hash TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    target TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS request_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    request_id TEXT NOT NULL DEFAULT '',
    user_id TEXT NOT NULL DEFAULT '',
    method TEXT NOT NULL DEFAULT '',
    route TEXT NOT NULL DEFAULT '',
    status INTEGER NOT NULL DEFAULT 0,
    duration_ms REAL NOT NULL DEFAULT 0,
    ip_hash TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_request_logs_ts ON request_logs (ts);

CREATE TABLE IF NOT EXISTS error_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    request_id TEXT NOT NULL DEFAULT '',
    user_id TEXT NOT NULL DEFAULT '',
    route TEXT NOT NULL DEFAULT '',
    error_type TEXT NOT NULL DEFAULT '',
    message TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS alert_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    rule TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'warning',
    message TEXT NOT NULL DEFAULT '',
    dedupe_key TEXT NOT NULL UNIQUE
);

"""


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    conn = _connect()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _one(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def _owner(owner_id: str | None) -> str:
    """Resolve an owner id; omitted owner means the configured local user."""
    from backend.config import local_owner_id

    value = str(owner_id or "").strip()
    return value or local_owner_id()


def init_db() -> None:
    from backend.config import local_owner_id

    local = local_owner_id().replace("'", "''")
    with _db() as conn:
        conn.executescript(SCHEMA)
        _ensure_column(conn, "example_pairs", "operation", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "feedback", "operation", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "analyses", "owner_id", f"TEXT NOT NULL DEFAULT '{local}'")
        _ensure_column(conn, "feedback", "owner_id", f"TEXT NOT NULL DEFAULT '{local}'")
        _ensure_column(conn, "calibration_log", "owner_id", f"TEXT NOT NULL DEFAULT '{local}'")
        # Owner scoping for object-level authorization. Legacy rows written
        # under the old shared 'default' owner are migrated to the configured
        # local user — there is no shared 'default' owner anymore.
        _ensure_column(conn, "documents", "owner_id", f"TEXT NOT NULL DEFAULT '{local}'")
        _ensure_column(conn, "reference_documents", "owner_id", f"TEXT NOT NULL DEFAULT '{local}'")
        _ensure_column(conn, "job_queue", "owner_id", f"TEXT NOT NULL DEFAULT '{local}'")
        for table in ("documents", "reference_documents", "job_queue",
                      "analyses", "feedback", "calibration_log"):
            conn.execute(
                f"UPDATE {table} SET owner_id = ? WHERE owner_id IN ('default', '')",
                (local_owner_id(),),
            )
        _retire_voice_tables(conn)
        conn.execute("DROP TABLE IF EXISTS llm_cache")
        _load_assets(conn)


def _ensure_column(
    conn: sqlite3.Connection, table: str, column: str, ddl: str
) -> None:
    columns = {str(row["name"]) for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in columns:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def _load_assets(conn: sqlite3.Connection) -> None:
    """Ship pre-computed static assets into local SQLite on first run."""
    assets_dir = Path(__file__).resolve().parent.parent / "engine" / "assets"
    if not assets_dir.is_dir():
        return
    for path in sorted(assets_dir.glob("*.json")):
        if path.name in {"checksums.json", "manifest.json"}:
            continue
        try:
            raw = path.read_text(encoding="utf-8")
            json.loads(raw)
        except (OSError, ValueError):
            continue
        sha = __import__("hashlib").sha256(raw.encode("utf-8")).hexdigest()
        conn.execute(
            "INSERT OR REPLACE INTO assets (name, sha256, json, loaded_at)"
            " VALUES (?, ?, ?, ?)",
            (path.stem, sha, raw, utcnow()),
        )


def _retire_voice_tables(conn: sqlite3.Connection) -> None:
    """Back up then drop the retired style-profile (voice) table."""
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'style_profiles'"
    ).fetchone()
    if row is None:
        return
    rows = [dict(item) for item in conn.execute("SELECT * FROM style_profiles").fetchall()]
    if rows:
        backup_dir = DATA_DIR / "backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = backup_dir / f"style_profiles_{stamp}.json"
        backup.write_text(
            json.dumps(rows, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    conn.execute("DROP TABLE style_profiles")


def reset_db_for_tests() -> None:
    with _db() as conn:
        conn.executescript(
            "DROP TABLE IF EXISTS feedback;"
            "DROP TABLE IF EXISTS llm_cache;"
            "DROP TABLE IF EXISTS example_pairs;"
            "DROP TABLE IF EXISTS analyses;"
            "DROP TABLE IF EXISTS reference_documents;"
            "DROP TABLE IF EXISTS versions;"
            "DROP TABLE IF EXISTS documents;"
            "DROP TABLE IF EXISTS job_events;"
            "DROP TABLE IF EXISTS job_queue;"
            "DROP TABLE IF EXISTS alert_events;"
            "DROP TABLE IF EXISTS error_events;"
            "DROP TABLE IF EXISTS request_logs;"
            "DROP TABLE IF EXISTS audit_events;"
            "DROP TABLE IF EXISTS rate_limits;"
            "DROP TABLE IF EXISTS usage_counters;"
            "DROP TABLE IF EXISTS webhook_events;"
            "DROP TABLE IF EXISTS subscriptions;"
            "DROP TABLE IF EXISTS sessions;"
            "DROP TABLE IF EXISTS users;"
        )
    init_db()


def create_document(title: str, source_type: str = "pasted", owner_id: str | None = None) -> int:
    owner_id = _owner(owner_id)
    now = utcnow()
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO documents (title, source_type, created_at, updated_at, owner_id)"
            " VALUES (?, ?, ?, ?, ?)",
            (title, source_type, now, now, owner_id),
        )
        return int(cur.lastrowid)


def update_document_title(document_id: int, title: str, owner_id: str | None = None) -> None:
    owner_id = _owner(owner_id)
    with _db() as conn:
        conn.execute(
            "UPDATE documents SET title = ?, updated_at = ? WHERE id = ? AND owner_id = ?",
            (title, utcnow(), document_id, owner_id),
        )


def get_document(document_id: int, owner_id: str | None = None) -> dict[str, Any] | None:
    owner_id = _owner(owner_id)
    with _db() as conn:
        return _one(
            conn.execute("SELECT * FROM documents WHERE id = ? AND owner_id = ?", (document_id, owner_id)).fetchone()
        )


def list_documents(limit: int = 100, owner_id: str | None = None) -> list[dict[str, Any]]:
    owner_id = _owner(owner_id)
    with _db() as conn:
        rows = conn.execute(
            "SELECT d.id, d.title, d.source_type, d.created_at, d.updated_at,"
            " (SELECT COUNT(*) FROM versions v WHERE v.document_id = d.id) AS version_count,"
            " (SELECT substr(v.content, 1, 240) FROM versions v"
            "   WHERE v.document_id = d.id ORDER BY v.id DESC LIMIT 1) AS latest_excerpt,"
            " (SELECT v.version_type FROM versions v"
            "   WHERE v.document_id = d.id ORDER BY v.id DESC LIMIT 1) AS latest_version_type"
            " FROM documents d WHERE d.owner_id = ?"
            " ORDER BY d.updated_at DESC, d.id DESC LIMIT ?",
            (owner_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]


def add_version(document_id: int, version_type: str, content: str) -> int:
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO versions (document_id, version_type, content, word_count,"
            " char_count, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (document_id, version_type, content, len(content.split()), len(content), utcnow()),
        )
        return int(cur.lastrowid)


def list_versions(document_id: int) -> list[dict[str, Any]]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT id, document_id, version_type, word_count, char_count, created_at"
            " FROM versions WHERE document_id = ? ORDER BY id DESC",
            (document_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def versions_with_content(document_id: int) -> list[dict[str, Any]]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT id, version_type, content, word_count, char_count, created_at"
            " FROM versions WHERE document_id = ? ORDER BY id",
            (document_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def get_version(version_id: int) -> dict[str, Any] | None:
    with _db() as conn:
        return _one(
            conn.execute("SELECT * FROM versions WHERE id = ?", (version_id,)).fetchone()
        )


def latest_version(document_id: int, version_type: str) -> str | None:
    with _db() as conn:
        row = conn.execute(
            "SELECT content FROM versions WHERE document_id = ? AND version_type = ?"
            " ORDER BY id DESC LIMIT 1",
            (document_id, version_type),
        ).fetchone()
        return str(row["content"]) if row is not None else None


def delete_document(document_id: int, owner_id: str | None = None) -> bool:
    owner_id = _owner(owner_id)
    with _db() as conn:
        cur = conn.execute("DELETE FROM documents WHERE id = ? AND owner_id = ?", (document_id, owner_id))
        return cur.rowcount > 0


def add_reference_document(title: str, content: str, word_count: int, owner_id: str | None = None) -> int:
    owner_id = _owner(owner_id)
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO reference_documents (title, content, word_count, created_at, owner_id)"
            " VALUES (?, ?, ?, ?, ?)",
            (title, content, word_count, utcnow(), owner_id),
        )
        return int(cur.lastrowid)


def list_reference_documents(owner_id: str | None = None) -> list[dict[str, Any]]:
    owner_id = _owner(owner_id)
    with _db() as conn:
        rows = conn.execute(
            "SELECT id, title, word_count, created_at FROM reference_documents WHERE owner_id = ? ORDER BY id DESC",
            (owner_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def reference_documents_with_content(owner_id: str | None = None) -> list[dict[str, Any]]:
    owner_id = _owner(owner_id)
    with _db() as conn:
        rows = conn.execute(
            "SELECT id, title, content, word_count FROM reference_documents"
            " WHERE owner_id = ? ORDER BY id",
            (owner_id,),
        ).fetchall()
        return [dict(row) for row in rows]


def delete_reference_document(document_id: int, owner_id: str | None = None) -> bool:
    owner_id = _owner(owner_id)
    with _db() as conn:
        cur = conn.execute("DELETE FROM reference_documents WHERE id = ? AND owner_id = ?", (document_id, owner_id))
        return cur.rowcount > 0


def add_analysis(kind: str, input_excerpt: str, result_json: str,
                 owner_id: str | None = None) -> int:
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO analyses (kind, input_excerpt, result_json, created_at, owner_id)"
            " VALUES (?, ?, ?, ?, ?)",
            (kind, input_excerpt, result_json, utcnow(), _owner(owner_id)),
        )
        return int(cur.lastrowid)


def list_analyses(kind: str | None = None, limit: int = 20,
                  owner_id: str | None = None) -> list[dict[str, Any]]:
    owner_id = _owner(owner_id)
    with _db() as conn:
        if kind is None:
            rows = conn.execute(
                "SELECT * FROM analyses WHERE owner_id = ? ORDER BY id DESC LIMIT ?",
                (owner_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM analyses WHERE owner_id = ? AND kind = ? ORDER BY id DESC LIMIT ?",
                (owner_id, kind, limit),
            ).fetchall()
        return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# Learning tables kept locally; no LLM cache
# ---------------------------------------------------------------------------

def example_pair_count() -> int:
    with _db() as conn:
        row = conn.execute("SELECT COUNT(*) AS total FROM example_pairs").fetchone()
        return int(row["total"]) if row is not None else 0


def seed_example_pairs() -> int:
    """Insert the bundled starter pairs once, when the table is empty."""
    if example_pair_count() or not _SEED_PATH.is_file():
        return 0
    try:
        data = json.loads(_SEED_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(data, list):
        return 0
    count = 0
    for item in data:
        if not isinstance(item, dict):
            continue
        source = str(item.get("source_text", "")).strip()
        rewritten = str(item.get("rewritten_text", "")).strip()
        if not source or not rewritten:
            continue
        add_example_pair(
            tone=str(item.get("tone", "casual")),
            strength=str(item.get("strength", "medium")),
            operation=str(item.get("operation", "keep")),
            source_text=source,
            rewritten_text=rewritten,
            rating=1,
        )
        count += 1
    return count


def add_example_pair(
    *,
    tone: str,
    strength: str,
    operation: str = "keep",
    source_text: str,
    rewritten_text: str,
    score_before: float = 0.0,
    score_after: float = 0.0,
    rating: int = 1,
) -> int:
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO example_pairs (tone, strength, operation, source_text,"
            " rewritten_text, score_before, score_after, rating, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                tone[:40], strength[:20], operation[:40], source_text, rewritten_text,
                float(score_before), float(score_after), int(rating), utcnow(),
            ),
        )
        return int(cur.lastrowid)


def list_example_pairs(
    *,
    tone: str | None = None,
    strength: str | None = None,
    operation: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    query = (
        "SELECT id, tone, strength, operation, source_text, rewritten_text,"
        " score_before, score_after, rating, created_at FROM example_pairs"
        " WHERE rating >= 0"
    )
    params: list[Any] = []
    if tone:
        query += " AND (tone = ? OR tone = 'any')"
        params.append(tone)
    if strength:
        query += " AND (strength = ? OR strength = 'any')"
        params.append(strength)
    if operation:
        query += " AND (operation = ? OR operation = '')"
        params.append(operation)
    query += " ORDER BY rating DESC, id DESC LIMIT ?"
    params.append(max(1, min(500, limit)))
    with _db() as conn:
        rows = conn.execute(query, params).fetchall()
        return [dict(row) for row in rows]


def add_feedback(
    *,
    version_id: int | None,
    sentence_idx: int | None,
    action: str,
    source_text: str = "",
    final_text: str = "",
    operation: str = "",
    owner_id: str | None = None,
) -> int:
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO feedback (version_id, sentence_idx, operation, action,"
            " source_text, final_text, created_at, owner_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                version_id, sentence_idx, operation[:40], action[:20],
                source_text, final_text, utcnow(), _owner(owner_id),
            ),
        )
        return int(cur.lastrowid)


def list_feedback(limit: int = 50, owner_id: str | None = None) -> list[dict[str, Any]]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT * FROM feedback WHERE owner_id = ? ORDER BY id DESC LIMIT ?",
            (_owner(owner_id), limit),
        ).fetchall()
        return [dict(row) for row in rows]


def clear_history(owner_id: str | None = None) -> int:
    """Remove the owner's documents/versions and analyses, keeping settings."""
    owner = _owner(owner_id)
    with _db() as conn:
        removed = conn.execute(
            "DELETE FROM documents WHERE owner_id = ?", (owner,)
        ).rowcount
        conn.execute("DELETE FROM analyses WHERE owner_id = ?", (owner,))
        return int(removed)


def cache_clear() -> int:
    """No LLM cache table; clearing local cache is a no-op."""
    return 0



def add_calibration(
    *,
    detector_name: str,
    external_percent: float,
    flagged_sentences: list[str],
    proxy_score: float,
    feature_snapshot: dict[str, Any],
    owner_id: str | None = None,
) -> int:
    with _db() as conn:
        cur = conn.execute(
            "INSERT INTO calibration_log (detector_name, external_percent,"
            " flagged_sentences, proxy_score, feature_snapshot, created_at, owner_id)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                detector_name[:120],
                float(external_percent),
                json.dumps(flagged_sentences, ensure_ascii=False),
                float(proxy_score),
                json.dumps(feature_snapshot, ensure_ascii=False),
                utcnow(), _owner(owner_id),
            ),
        )
        return int(cur.lastrowid)


def list_calibration(limit: int = 500, owner_id: str | None = None) -> list[dict[str, Any]]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT * FROM calibration_log WHERE owner_id = ? ORDER BY id DESC LIMIT ?",
            (_owner(owner_id), max(1, min(5000, limit))),
        ).fetchall()
        return [dict(row) for row in rows]


def set_rule_stat(rule_id: str, accepted: int, rejected: int) -> None:
    with _db() as conn:
        conn.execute(
            "INSERT INTO rule_stats (rule_id, accepted, rejected, updated_at)"
            " VALUES (?, ?, ?, ?)"
            " ON CONFLICT(rule_id) DO UPDATE SET accepted=excluded.accepted,"
            " rejected=excluded.rejected, updated_at=excluded.updated_at",
            (rule_id, int(accepted), int(rejected), utcnow()),
        )


def list_rule_stats() -> list[dict[str, Any]]:
    with _db() as conn:
        rows = conn.execute("SELECT * FROM rule_stats ORDER BY rule_id").fetchall()
        return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# SaaS operating layer: users, sessions, subscriptions, quotas, audit, logs
# ---------------------------------------------------------------------------


def create_user(
    *,
    user_id: str,
    email: str | None,
    password_hash: str | None,
    auth_provider: str,
    external_sub: str | None = None,
    display_name: str = "",
    is_admin: bool = False,
) -> dict[str, Any] | None:
    now = utcnow()
    try:
        with _db() as conn:
            conn.execute(
                "INSERT INTO users (id, email, password_hash, auth_provider,"
                " external_sub, display_name, is_admin, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (user_id, email, password_hash, auth_provider, external_sub,
                 display_name[:200], 1 if is_admin else 0, now, now),
            )
    except sqlite3.IntegrityError:
        return None
    return get_user(user_id)


def get_user(user_id: str) -> dict[str, Any] | None:
    with _db() as conn:
        return _one(conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone())


def get_user_by_email(email: str) -> dict[str, Any] | None:
    with _db() as conn:
        return _one(
            conn.execute("SELECT * FROM users WHERE lower(email) = lower(?)", (email,)).fetchone()
        )


def get_user_by_external(provider: str, external_sub: str) -> dict[str, Any] | None:
    with _db() as conn:
        return _one(
            conn.execute(
                "SELECT * FROM users WHERE auth_provider = ? AND external_sub = ?",
                (provider, external_sub),
            ).fetchone()
        )


def update_user_plan(user_id: str, plan: str) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE users SET plan = ?, updated_at = ? WHERE id = ?",
            (plan, utcnow(), user_id),
        )


def set_training_consent(user_id: str, granted: bool) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE users SET training_consent = ?, updated_at = ? WHERE id = ?",
            (1 if granted else 0, utcnow(), user_id),
        )


def get_user_settings(user_id: str) -> dict[str, Any]:
    row = get_user(user_id)
    if row is None:
        return {}
    try:
        data = json.loads(row.get("settings_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def set_user_settings(user_id: str, settings: dict[str, Any]) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE users SET settings_json = ?, updated_at = ? WHERE id = ?",
            (json.dumps(settings, ensure_ascii=False), utcnow(), user_id),
        )


def delete_user_row(user_id: str) -> None:
    with _db() as conn:
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))


def create_session(*, session_id: str, user_id: str, refresh_hash: str,
                   expires_at: float) -> None:
    with _db() as conn:
        conn.execute(
            "INSERT INTO sessions (id, user_id, refresh_hash, expires_at, created_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (session_id, user_id, refresh_hash, expires_at, time.time()),
        )


def get_session_by_hash(refresh_hash: str) -> dict[str, Any] | None:
    with _db() as conn:
        return _one(
            conn.execute(
                "SELECT * FROM sessions WHERE refresh_hash = ?", (refresh_hash,)
            ).fetchone()
        )


def touch_session(session_id: str) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE sessions SET last_used_at = ? WHERE id = ?", (time.time(), session_id)
        )


def revoke_session_by_hash(refresh_hash: str) -> None:
    with _db() as conn:
        conn.execute(
            "UPDATE sessions SET revoked = 1 WHERE refresh_hash = ?", (refresh_hash,)
        )


def revoke_all_sessions(user_id: str) -> None:
    with _db() as conn:
        conn.execute("UPDATE sessions SET revoked = 1 WHERE user_id = ?", (user_id,))


def upsert_subscription(user_id: str, **fields: Any) -> None:
    columns = {
        "provider": str(fields.get("provider") or "stripe"),
        "customer_id": str(fields.get("customer_id") or ""),
        "subscription_id": str(fields.get("subscription_id") or ""),
        "price_id": str(fields.get("price_id") or ""),
        "plan": str(fields.get("plan") or "free"),
        "status": str(fields.get("status") or "free"),
        "current_period_end": fields.get("current_period_end"),
        "dunning_started_at": fields.get("dunning_started_at"),
    }
    with _db() as conn:
        conn.execute(
            "INSERT INTO subscriptions (user_id, provider, customer_id,"
            " subscription_id, price_id, plan, status, current_period_end,"
            " dunning_started_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT(user_id) DO UPDATE SET provider=excluded.provider,"
            " customer_id=excluded.customer_id,"
            " subscription_id=excluded.subscription_id, price_id=excluded.price_id,"
            " plan=excluded.plan, status=excluded.status,"
            " current_period_end=excluded.current_period_end,"
            " dunning_started_at=excluded.dunning_started_at,"
            " updated_at=excluded.updated_at",
            (user_id, *columns.values(), utcnow()),
        )


def get_subscription(user_id: str) -> dict[str, Any] | None:
    with _db() as conn:
        return _one(
            conn.execute("SELECT * FROM subscriptions WHERE user_id = ?", (user_id,)).fetchone()
        )


def claim_webhook_event(provider: str, event_id: str, event_type: str,
                        payload_hash: str) -> bool:
    """Atomically claim a webhook event id; False means it was seen before."""
    with _db() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO webhook_events"
            " (provider, event_id, event_type, payload_hash, processed_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (provider, event_id, event_type, payload_hash, time.time()),
        )
        return cur.rowcount > 0


def release_webhook_event(provider: str, event_id: str) -> None:
    """Undo a webhook claim after a processing failure so Stripe can retry."""
    with _db() as conn:
        conn.execute(
            "DELETE FROM webhook_events WHERE provider = ? AND event_id = ?",
            (provider, event_id),
        )


def _reset_iso(now: datetime, kind: str) -> str:
    if kind == "day":
        nxt = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    else:
        if now.month == 12:
            nxt = now.replace(year=now.year + 1, month=1, day=1,
                              hour=0, minute=0, second=0, microsecond=0)
        else:
            nxt = now.replace(month=now.month + 1, day=1,
                              hour=0, minute=0, second=0, microsecond=0)
    return nxt.astimezone(timezone.utc).isoformat()


def consume_words(user_id: str, words: int, *, daily_limit: int,
                  monthly_limit: int, now: datetime | None = None) -> dict[str, Any]:
    """Atomically check and consume word quota for both periods.

    Both counters are updated inside one ``BEGIN IMMEDIATE`` transaction, so
    concurrent submissions cannot overspend a limit.
    """
    now = now or datetime.now(timezone.utc)
    day_key = now.date().isoformat()
    month_key = now.strftime("%Y-%m")
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        rows = {
            row["period_key"]: int(row["used"])
            for row in conn.execute(
                "SELECT period_key, used FROM usage_counters"
                " WHERE user_id = ? AND metric = 'words' AND period_key IN (?, ?)",
                (user_id, day_key, month_key),
            ).fetchall()
        }
        used_day = rows.get(day_key, 0)
        used_month = rows.get(month_key, 0)
        result = {
            "allowed": True,
            "used_day": used_day,
            "used_month": used_month,
            "limit_day": daily_limit,
            "limit_month": monthly_limit,
            "reset_day_at": _reset_iso(now, "day"),
            "reset_month_at": _reset_iso(now, "month"),
            "exceeded": None,
        }
        if daily_limit and (words > daily_limit or used_day + words > daily_limit):
            result.update(allowed=False, exceeded="day")
            conn.rollback()
            return result
        if monthly_limit and (words > monthly_limit or used_month + words > monthly_limit):
            result.update(allowed=False, exceeded="month")
            conn.rollback()
            return result
        for period_key in (day_key, month_key):
            conn.execute(
                "INSERT INTO usage_counters (user_id, metric, period_key, used)"
                " VALUES (?, 'words', ?, ?)"
                " ON CONFLICT(user_id, metric, period_key)"
                " DO UPDATE SET used = used + excluded.used",
                (user_id, period_key, int(words)),
            )
        conn.commit()
        result["used_day"] = used_day + int(words)
        result["used_month"] = used_month + int(words)
        return result
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def get_usage(user_id: str, now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    day_key = now.date().isoformat()
    month_key = now.strftime("%Y-%m")
    with _db() as conn:
        rows = {
            row["period_key"]: int(row["used"])
            for row in conn.execute(
                "SELECT period_key, used FROM usage_counters WHERE user_id = ?"
                " AND metric = 'words' AND period_key IN (?, ?)",
                (user_id, day_key, month_key),
            ).fetchall()
        }
    return {
        "used_day": rows.get(day_key, 0),
        "used_month": rows.get(month_key, 0),
        "reset_day_at": _reset_iso(now, "day"),
        "reset_month_at": _reset_iso(now, "month"),
    }


def rate_limit_hit(key: str, *, limit: int, window_seconds: int,
                   now_ts: float | None = None) -> dict[str, Any]:
    """Atomically record one hit in a fixed window; return the verdict."""
    now_ts = time.time() if now_ts is None else float(now_ts)
    window = max(1, int(window_seconds))
    window_start = int(now_ts // window) * window
    conn = _connect()
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT window_start, hits FROM rate_limits WHERE limit_key = ?", (key,)
        ).fetchone()
        if row is None or int(row["window_start"]) != window_start:
            hits = 1
            conn.execute(
                "INSERT INTO rate_limits (limit_key, window_start, hits) VALUES (?, ?, ?)"
                " ON CONFLICT(limit_key) DO UPDATE SET window_start=excluded.window_start,"
                " hits=excluded.hits",
                (key, window_start, hits),
            )
        else:
            hits = int(row["hits"]) + 1
            conn.execute(
                "UPDATE rate_limits SET hits = ? WHERE limit_key = ?", (hits, key)
            )
        conn.commit()
        return {
            "allowed": hits <= int(limit),
            "hits": hits,
            "limit": int(limit),
            "reset_at": window_start + window,
        }
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def record_audit(*, actor_user_id: str, ip_hash: str, action: str, target: str = "",
                 metadata: dict[str, Any] | None = None) -> None:
    with _db() as conn:
        conn.execute(
            "INSERT INTO audit_events (ts, actor_user_id, ip_hash, action, target,"
            " metadata_json) VALUES (?, ?, ?, ?, ?, ?)",
            (time.time(), actor_user_id or "", ip_hash or "", action[:80],
             target[:200], json.dumps(metadata or {}, ensure_ascii=False)),
        )


def list_audit(limit: int = 100, actor_user_id: str | None = None) -> list[dict[str, Any]]:
    limit = max(1, min(1000, int(limit)))
    with _db() as conn:
        if actor_user_id:
            rows = conn.execute(
                "SELECT * FROM audit_events WHERE actor_user_id = ? ORDER BY id DESC LIMIT ?",
                (actor_user_id, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM audit_events ORDER BY id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(row) for row in rows]


def add_request_log(*, request_id: str, user_id: str, method: str, route: str,
                    status: int, duration_ms: float, ip_hash: str = "") -> None:
    with _db() as conn:
        conn.execute(
            "INSERT INTO request_logs (ts, request_id, user_id, method, route,"
            " status, duration_ms, ip_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (time.time(), request_id, user_id, method, route, int(status),
             float(duration_ms), ip_hash),
        )


def recent_request_logs(since_ts: float, limit: int = 5000) -> list[dict[str, Any]]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT status, duration_ms FROM request_logs WHERE ts >= ?"
            " ORDER BY ts DESC LIMIT ?",
            (float(since_ts), max(1, min(20000, int(limit)))),
        ).fetchall()
        return [dict(row) for row in rows]


def add_error_event(*, request_id: str, user_id: str, route: str,
                    error_type: str, message: str) -> None:
    with _db() as conn:
        conn.execute(
            "INSERT INTO error_events (ts, request_id, user_id, route, error_type,"
            " message) VALUES (?, ?, ?, ?, ?, ?)",
            (time.time(), request_id, user_id or "", route or "",
             error_type[:120], message[:500]),
        )


def add_alert(*, rule: str, severity: str, message: str, dedupe_key: str) -> bool:
    with _db() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO alert_events (ts, rule, severity, message, dedupe_key)"
            " VALUES (?, ?, ?, ?, ?)",
            (time.time(), rule, severity, message[:500], dedupe_key),
        )
        return cur.rowcount > 0


def job_status_counts(since_ts: float) -> dict[str, int]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT status, COUNT(*) AS n FROM job_queue WHERE created_at >= ? GROUP BY status",
            (float(since_ts),),
        ).fetchall()
        return {str(row["status"]): int(row["n"]) for row in rows}


def recent_finished_job_results(since_ts: float, limit: int = 500) -> list[dict[str, Any]]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT result FROM job_queue WHERE status = 'done' AND result IS NOT NULL"
            " AND created_at >= ? ORDER BY created_at DESC LIMIT ?",
            (float(since_ts), max(1, min(5000, int(limit)))),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                data = json.loads(row["result"])
            except (TypeError, ValueError):
                continue
            if isinstance(data, dict):
                out.append(data)
        return out


def delete_user_data(user_id: str) -> dict[str, Any]:
    """Delete everything a user owns (but not the user row itself)."""
    counts: dict[str, Any] = {}
    with _db() as conn:
        job_ids = [
            str(row["id"]) for row in conn.execute(
                "SELECT id FROM job_queue WHERE owner_id = ?", (user_id,)
            ).fetchall()
        ]
        for job_id in job_ids:
            conn.execute("DELETE FROM job_events WHERE job_id = ?", (job_id,))
        counts["jobs"] = conn.execute(
            "DELETE FROM job_queue WHERE owner_id = ?", (user_id,)
        ).rowcount
        counts["documents"] = conn.execute(
            "DELETE FROM documents WHERE owner_id = ?", (user_id,)
        ).rowcount
        counts["references"] = conn.execute(
            "DELETE FROM reference_documents WHERE owner_id = ?", (user_id,)
        ).rowcount
        counts["analyses"] = conn.execute(
            "DELETE FROM analyses WHERE owner_id = ?", (user_id,)
        ).rowcount
        counts["feedback"] = conn.execute(
            "DELETE FROM feedback WHERE owner_id = ?", (user_id,)
        ).rowcount
        counts["calibration"] = conn.execute(
            "DELETE FROM calibration_log WHERE owner_id = ?", (user_id,)
        ).rowcount
        counts["usage"] = conn.execute(
            "DELETE FROM usage_counters WHERE user_id = ?", (user_id,)
        ).rowcount
        counts["sessions"] = conn.execute(
            "DELETE FROM sessions WHERE user_id = ?", (user_id,)
        ).rowcount
        counts["subscription"] = conn.execute(
            "DELETE FROM subscriptions WHERE user_id = ?", (user_id,)
        ).rowcount
    return counts


def purge_expired(retention_days: int) -> dict[str, Any]:
    """Delete aged user content and operational logs (0 disables purging)."""
    if retention_days <= 0:
        return {}
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=int(retention_days))
    cutoff_iso = cutoff_dt.isoformat(timespec="seconds")
    cutoff_ts = cutoff_dt.timestamp()
    counts: dict[str, Any] = {}
    with _db() as conn:
        counts["documents"] = conn.execute(
            "DELETE FROM documents WHERE created_at < ?", (cutoff_iso,)
        ).rowcount
        counts["references"] = conn.execute(
            "DELETE FROM reference_documents WHERE created_at < ?", (cutoff_iso,)
        ).rowcount
        counts["analyses"] = conn.execute(
            "DELETE FROM analyses WHERE created_at < ?", (cutoff_iso,)
        ).rowcount
        counts["feedback"] = conn.execute(
            "DELETE FROM feedback WHERE created_at < ?", (cutoff_iso,)
        ).rowcount
        counts["calibration"] = conn.execute(
            "DELETE FROM calibration_log WHERE created_at < ?", (cutoff_iso,)
        ).rowcount
        counts["request_logs"] = conn.execute(
            "DELETE FROM request_logs WHERE ts < ?", (cutoff_ts,)
        ).rowcount
        counts["audit_events"] = conn.execute(
            "DELETE FROM audit_events WHERE ts < ?", (cutoff_ts,)
        ).rowcount
        counts["error_events"] = conn.execute(
            "DELETE FROM error_events WHERE ts < ?", (cutoff_ts,)
        ).rowcount
        counts["rate_limits"] = conn.execute(
            "DELETE FROM rate_limits WHERE window_start < ?", (cutoff_ts,)
        ).rowcount
    return counts
