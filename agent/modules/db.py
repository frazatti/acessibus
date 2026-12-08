import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSIONS_DIR = os.path.join(BASE_DIR, "sessions")
DB_PATH = os.path.join(SESSIONS_DIR, "acessibus.db")
LEGACY_USERS_PATH = os.path.join(BASE_DIR, "users.json")

_init_lock = threading.Lock()
_initialized = False


def _raw_connect() -> sqlite3.Connection:
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


def _migrate_legacy_users(conn: sqlite3.Connection) -> None:
    """Importa usuários existentes de agent/users.json para o SQLite (idempotente)."""
    if not os.path.exists(LEGACY_USERS_PATH):
        return
    try:
        with open(LEGACY_USERS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        users = data.get("users", []) if isinstance(data, dict) else []
        now = int(time.time())
        for u in users:
            uname = (u.get("username") or "").strip()
            name = (u.get("name") or uname).strip()
            phash = (u.get("password_hash") or "").strip()
            if uname and phash:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO users (username, name, password_hash, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (uname, name, phash, now),
                )
    except Exception as e:
        print(f"[DB] Aviso ao migrar users.json para SQLite: {e}", flush=True)


def init_db() -> None:
    global _initialized
    if _initialized:
        return
    with _init_lock:
        if _initialized:
            return
        with _raw_connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS favorites (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    alias_norm TEXT NOT NULL,
                    alias TEXT NOT NULL,
                    address TEXT NOT NULL,
                    lat REAL,
                    lng REAL,
                    place_id TEXT,
                    updated_at INTEGER NOT NULL,
                    UNIQUE(user_id, alias_norm)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    username TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    password_hash TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL,
                    action TEXT NOT NULL,
                    detail TEXT NOT NULL,
                    ip TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    state_json TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (user_id, session_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    user_msg TEXT NOT NULL,
                    agent_msg TEXT NOT NULL,
                    ts TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_messages_user_session
                ON messages(user_id, session_id, id)
                """
            )
            _migrate_legacy_users(conn)
            conn.commit()
        _initialized = True


def connect() -> sqlite3.Connection:
    init_db()
    return _raw_connect()


# ============================================================================
# Senhas (scrypt com salt + compatibilidade retroativa com SHA-256 legado)
# ============================================================================
def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return f"scrypt:{salt.hex()}:{dk.hex()}"


def verify_password(password: str, stored_hash: str) -> Tuple[bool, bool]:
    """Retorna (valido, precisa_upgrade_para_scrypt)."""
    if not stored_hash:
        return False, False
    if stored_hash.startswith("scrypt:"):
        parts = stored_hash.split(":")
        if len(parts) != 3:
            return False, False
        try:
            salt = bytes.fromhex(parts[1])
            expected = bytes.fromhex(parts[2])
        except ValueError:
            return False, False
        dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=len(expected))
        return hmac.compare_digest(dk, expected), False

    # Compatibilidade com hashes SHA-256 antigos vindos de users.json
    legacy_hex = hashlib.sha256(password.encode("utf-8")).hexdigest()
    ok = hmac.compare_digest(legacy_hex, stored_hash)
    return ok, ok


# ============================================================================
# Tokens assinados (HMAC-SHA256)
# ============================================================================
def _get_signing_secret() -> bytes:
    raw = (os.getenv("AUTH_SECRET") or os.getenv("ADMIN_TOKEN") or "acessibus-dev-signing-key").strip()
    return hashlib.sha256(raw.encode("utf-8")).digest()


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def create_auth_token(username: str, name: str, ttl_sec: int = 7 * 24 * 3600) -> str:
    now = int(time.time())
    payload = {
        "sub": username,
        "name": name,
        "iat": now,
        "exp": now + ttl_sec,
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
    sig = hmac.new(_get_signing_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64url_encode(sig)}"


def verify_auth_token(token: str) -> Optional[Dict[str, Any]]:
    if not token or "." not in token:
        return None
    parts = token.split(".", 1)
    if len(parts) != 2:
        return None
    payload_b64, sig_b64 = parts
    expected_sig = hmac.new(_get_signing_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    try:
        provided_sig = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None


# ============================================================================
# Usuários (SQLite)
# ============================================================================
def list_users_db() -> List[Dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT username, name, created_at FROM users ORDER BY username COLLATE NOCASE ASC"
        ).fetchall()
    return [{"username": r["username"], "name": r["name"], "created_at": r["created_at"]} for r in rows]


def create_user_db(username: str, name: str, password: str) -> Dict[str, Any]:
    now = int(time.time())
    phash = hash_password(password)
    with connect() as conn:
        try:
            conn.execute(
                "INSERT INTO users (username, name, password_hash, created_at) VALUES (?, ?, ?, ?)",
                (username, name, phash, now),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            raise FileExistsError(f"Usuário '{username}' já existe.")
    return {"username": username, "name": name, "created_at": now}


def delete_user_db(username: str) -> bool:
    with connect() as conn:
        cur = conn.execute("DELETE FROM users WHERE username = ?", (username,))
        conn.commit()
        return cur.rowcount > 0


def verify_user_credentials_db(username: str, password: str) -> Optional[Dict[str, str]]:
    uname = (username or "").strip()
    if not uname or not password:
        return None
    with connect() as conn:
        row = conn.execute(
            "SELECT username, name, password_hash FROM users WHERE username = ?",
            (uname,),
        ).fetchone()
        if not row:
            return None
        ok, needs_upgrade = verify_password(password, row["password_hash"])
        if not ok:
            return None
        if needs_upgrade:
            new_hash = hash_password(password)
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE username = ?",
                (new_hash, uname),
            )
            conn.commit()
        return {"username": row["username"], "name": row["name"]}


# ============================================================================
# Auditoria Administrativa (SQLite)
# ============================================================================
def record_audit_db(action: str, detail: str = "", ip: str = "unknown") -> None:
    now = int(time.time())
    with connect() as conn:
        conn.execute(
            "INSERT INTO audit_log (ts, action, detail, ip) VALUES (?, ?, ?, ?)",
            (now, str(action)[:80], str(detail)[:500], str(ip)[:80]),
        )
        # Mantém até 500 registros recentes para não crescer indefinidamente
        conn.execute(
            """
            DELETE FROM audit_log
            WHERE id NOT IN (SELECT id FROM audit_log ORDER BY id DESC LIMIT 500)
            """
        )
        conn.commit()


def list_audit_db(limit: int = 100) -> List[Dict[str, Any]]:
    max_items = max(1, min(500, int(limit or 100)))
    with connect() as conn:
        rows = conn.execute(
            "SELECT ts, action, detail, ip FROM audit_log ORDER BY id DESC LIMIT ?",
            (max_items,),
        ).fetchall()
    return [dict(r) for r in rows]


def count_persisted_sessions_db() -> int:
    with connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS cnt FROM sessions").fetchone()
    return int(row["cnt"]) if row else 0
