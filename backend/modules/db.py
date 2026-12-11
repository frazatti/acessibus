import base64
import hashlib
import hmac
import json
import math
import os
import secrets
import sqlite3
import threading
import time
from datetime import date
from typing import Any, Dict, List, Optional, Tuple
from modules.time_utils import fromtimestamp_br, now_br

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSIONS_DIR = os.path.join(BASE_DIR, "sessions")
DB_PATH = os.path.join(SESSIONS_DIR, "acessibus.db")
LEGACY_USERS_PATH = os.path.join(BASE_DIR, "users.json")

_init_lock = threading.Lock()
_initialized = False
_thread_local = threading.local()


def _configure_conn(conn: sqlite3.Connection) -> sqlite3.Connection:
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA mmap_size=67108864;")
    return conn


def _raw_connect() -> sqlite3.Connection:
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    return _configure_conn(conn)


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
                    created_at INTEGER NOT NULL,
                    preferences_json TEXT NOT NULL DEFAULT '{}'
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
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transit_telemetry (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    line_code TEXT NOT NULL,
                    boarding_stop TEXT NOT NULL,
                    arrival_stop TEXT NOT NULL,
                    day_type TEXT NOT NULL,
                    hour_bucket INTEGER NOT NULL,
                    predicted_sec INTEGER,
                    actual_sec INTEGER NOT NULL,
                    distance_m INTEGER,
                    day_date TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_telemetry_segment
                ON transit_telemetry(line_code, day_type, hour_bucket)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS recent_trips (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    origin_label TEXT NOT NULL,
                    origin_lat REAL,
                    origin_lng REAL,
                    dest_label TEXT NOT NULL,
                    dest_lat REAL,
                    dest_lng REAL,
                    dest_place_id TEXT,
                    lines_summary TEXT,
                    created_at INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_recent_trips_user
                ON recent_trips(user_id, id DESC)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    session_id TEXT,
                    line_code TEXT,
                    stop_name TEXT,
                    departure_time TEXT,
                    message TEXT NOT NULL,
                    trigger_at INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    created_at INTEGER NOT NULL,
                    triggered_at INTEGER
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_reminders_due
                ON reminders(status, trigger_at)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_reminders_user
                ON reminders(user_id, status, trigger_at)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS token_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id TEXT NOT NULL,
                    session_id TEXT,
                    channel TEXT NOT NULL,
                    model TEXT NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    total_tokens INTEGER NOT NULL DEFAULT 0,
                    ts INTEGER NOT NULL,
                    day_date TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_token_usage_user_day
                ON token_usage(user_id, day_date)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_token_usage_model_day
                ON token_usage(model, day_date)
                """
            )
            # Migração idempotente: garante coluna preferences_json em bancos existentes
            user_cols = {r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
            if "preferences_json" not in user_cols:
                conn.execute("ALTER TABLE users ADD COLUMN preferences_json TEXT NOT NULL DEFAULT '{}'")
            _migrate_legacy_users(conn)
            conn.commit()
        _initialized = True


def connect() -> sqlite3.Connection:
    """Retorna conexão SQLite persistente por thread (evita abrir/fechar conexão e reexecutar PRAGMAs a cada query)."""
    init_db()
    conn: Optional[sqlite3.Connection] = getattr(_thread_local, "conn", None)
    if conn is not None:
        try:
            conn.execute("SELECT 1")
            return conn
        except sqlite3.Error:
            try:
                conn.close()
            except Exception:
                pass
            _thread_local.conn = None
    conn = _raw_connect()
    _thread_local.conn = conn
    return conn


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


def update_user_password_db(username: str, new_password: str) -> bool:
    phash = hash_password(new_password)
    with connect() as conn:
        cur = conn.execute(
            "UPDATE users SET password_hash = ? WHERE username = ?",
            (phash, username),
        )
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


def get_user_preferences_db(username: str) -> Dict[str, Any]:
    """Retorna o dicionário de preferências salvas do usuário (vazio {} se ainda não configurado)."""
    uname = (username or "").strip()
    if not uname:
        return {}
    with connect() as conn:
        row = conn.execute(
            "SELECT preferences_json FROM users WHERE username = ?",
            (uname,),
        ).fetchone()
    if not row or not row["preferences_json"]:
        return {}
    try:
        parsed = json.loads(row["preferences_json"])
        return parsed if isinstance(parsed, dict) else {}
    except Exception:
        return {}


def update_user_preferences_db(username: str, updates: Dict[str, Any]) -> Dict[str, Any]:
    """Mescla atualizações no JSON de preferências do usuário e persiste no SQLite."""
    uname = (username or "").strip()
    current = get_user_preferences_db(uname) if uname else {}
    merged = dict(current)
    for k, v in (updates or {}).items():
        if v is None:
            merged.pop(k, None)
        else:
            merged[k] = v
    if uname:
        payload = json.dumps(merged, ensure_ascii=False)
        with connect() as conn:
            conn.execute(
                "UPDATE users SET preferences_json = ? WHERE username = ?",
                (payload, uname),
            )
            conn.commit()
    return merged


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


def save_session_state_only(user_id: str, session_id: str, state: Dict[str, Any]) -> None:
    """Persiste apenas o estado da sessão no SQLite (usado em voz/GPS sem criar mensagens artificiais)."""
    now_ts = int(time.time())
    state_json = json.dumps(state or {}, ensure_ascii=False, default=str)
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO sessions (user_id, session_id, state_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(user_id, session_id) DO UPDATE SET
                state_json = excluded.state_json,
                updated_at = excluded.updated_at
            """,
            (str(user_id), str(session_id), state_json, now_ts),
        )
        conn.commit()


def prune_old_sessions_db(days: int = 30) -> int:
    """Remove sessões e mensagens inativas há mais de N dias."""
    cutoff = int(time.time()) - max(1, int(days)) * 86400
    with connect() as conn:
        old_rows = conn.execute(
            "SELECT user_id, session_id FROM sessions WHERE updated_at < ?",
            (cutoff,),
        ).fetchall()
        for r in old_rows:
            conn.execute(
                "DELETE FROM messages WHERE user_id = ? AND session_id = ?",
                (r["user_id"], r["session_id"]),
            )
        cur = conn.execute("DELETE FROM sessions WHERE updated_at < ?", (cutoff,))
        conn.commit()
        return cur.rowcount


def create_backup_file(dest_path: str) -> str:
    """Cria cópia consistente do banco SQLite usando a API nativa backup() (seguro com WAL ativo)."""
    init_db()
    src = _raw_connect()
    try:
        dst = sqlite3.connect(dest_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return dest_path


# ============================================================================
# Telemetria Anonimizada de Tempo de Viagem (LGPD-safe: sem user_id / session_id)
# ============================================================================
def _norm_stop(text: str) -> str:
    return " ".join((text or "").strip().lower().split())[:120]


def record_transit_observation(
    line_code: str,
    boarding_stop: str,
    arrival_stop: str,
    day_type: str,
    hour_bucket: int,
    actual_sec: int,
    predicted_sec: Optional[int] = None,
    distance_m: Optional[int] = None,
) -> bool:
    """Registra tempo real anonimizado de um trecho de ônibus (filtra outliers < 60s ou > 3h)."""
    if actual_sec < 60 or actual_sec > 10800:
        return False
    line = (line_code or "").strip().upper()[:24]
    b_stop = _norm_stop(boarding_stop)
    a_stop = _norm_stop(arrival_stop)
    if not line or not b_stop or not a_stop:
        return False

    day_date = now_br().strftime("%Y-%m-%d")
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO transit_telemetry
                (line_code, boarding_stop, arrival_stop, day_type, hour_bucket, predicted_sec, actual_sec, distance_m, day_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                line,
                b_stop,
                a_stop,
                day_type,
                max(0, min(23, int(hour_bucket))),
                int(predicted_sec) if predicted_sec and predicted_sec > 0 else None,
                int(actual_sec),
                int(distance_m) if distance_m and distance_m > 0 else None,
                day_date,
            ),
        )
        conn.commit()
    return True


def _recency_weight(day_date_str: str, half_life_days: float = 14.0) -> float:
    """Peso exponencial por recência (meia-vida padrão de 14 dias)."""
    try:
        d = date.fromisoformat((day_date_str or "")[:10])
        age_days = max(0, (date.today() - d).days)
        return math.exp(-math.log(2.0) * age_days / half_life_days)
    except Exception:
        return 0.5


def _simple_quantile(sorted_vals: List[float], q: float) -> float:
    if not sorted_vals:
        return 0.0
    if len(sorted_vals) == 1:
        return sorted_vals[0]
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(len(sorted_vals) - 1, lo + 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _filter_iqr_outliers(pairs: List[Tuple[float, float]]) -> List[Tuple[float, float]]:
    """Remove outliers anormais pelo método IQR (1.5 × intervalo interquartil)."""
    if len(pairs) < 4:
        return pairs
    vals = sorted(v for v, _ in pairs)
    q1 = _simple_quantile(vals, 0.25)
    q3 = _simple_quantile(vals, 0.75)
    iqr = q3 - q1
    if iqr <= 0:
        return pairs
    lo = q1 - 1.5 * iqr
    hi = q3 + 1.5 * iqr
    filtered = [(v, w) for v, w in pairs if lo <= v <= hi]
    return filtered if len(filtered) >= 2 else pairs


def _weighted_quantile(pairs: List[Tuple[float, float]], q: float) -> float:
    """Calcula quantil ponderado (0.25 = P25, 0.50 = mediana ponderada, 0.75 = P75)."""
    ordered = sorted(pairs, key=lambda x: x[0])
    total_w = sum(w for _, w in ordered)
    if total_w <= 0:
        return ordered[len(ordered) // 2][0]
    target = q * total_w
    acc = 0.0
    for val, w in ordered:
        acc += w
        if acc >= target:
            return val
    return ordered[-1][0]


def get_empirical_segment_eta(
    line_code: str,
    boarding_stop: str,
    arrival_stop: str,
    day_type: str,
    hour_bucket: int,
    distance_m: Optional[int] = None,
    min_samples: int = 3,
) -> Optional[Dict[str, Any]]:
    """Estima tempo real (mediana ponderada + P25–P75) com decaimento por recência (14d), filtro IQR e fallback por velocidade da linha."""
    line = (line_code or "").strip().upper()[:24]
    b_stop = _norm_stop(boarding_stop)
    a_stop = _norm_stop(arrival_stop)
    if not line:
        return None

    pairs: List[Tuple[float, float]] = []
    scope = ""

    with connect() as conn:
        if b_stop and a_stop:
            # 1. Mesmo trecho + mesmo tipo de dia + faixa horária (±1h)
            rows = conn.execute(
                """
                SELECT actual_sec, day_date FROM transit_telemetry
                WHERE line_code = ? AND boarding_stop = ? AND arrival_stop = ?
                  AND day_type = ? AND ABS(hour_bucket - ?) <= 1
                ORDER BY id DESC LIMIT 60
                """,
                (line, b_stop, a_stop, day_type, int(hour_bucket)),
            ).fetchall()
            if len(rows) >= min_samples:
                pairs = [(float(r["actual_sec"]), _recency_weight(r["day_date"])) for r in rows]
                scope = "trecho_horario"
            else:
                # 2. Mesmo trecho + mesmo tipo de dia (qualquer hora)
                rows = conn.execute(
                    """
                    SELECT actual_sec, day_date FROM transit_telemetry
                    WHERE line_code = ? AND boarding_stop = ? AND arrival_stop = ?
                      AND day_type = ?
                    ORDER BY id DESC LIMIT 60
                    """,
                    (line, b_stop, a_stop, day_type),
                ).fetchall()
                if len(rows) >= min_samples:
                    pairs = [(float(r["actual_sec"]), _recency_weight(r["day_date"])) for r in rows]
                    scope = "trecho_dia"

        # 3. Fallback por velocidade real (m/s) da mesma linha naquela faixa horária/dia
        if not pairs and distance_m and int(distance_m) >= 200:
            dist_val = float(distance_m)
            speed_rows = conn.execute(
                """
                SELECT distance_m, actual_sec, day_date FROM transit_telemetry
                WHERE line_code = ? AND day_type = ? AND ABS(hour_bucket - ?) <= 1
                  AND distance_m IS NOT NULL AND distance_m >= 200 AND actual_sec >= 60
                ORDER BY id DESC LIMIT 60
                """,
                (line, day_type, int(hour_bucket)),
            ).fetchall()
            scope = "velocidade_linha_horario"
            if len(speed_rows) < min_samples:
                speed_rows = conn.execute(
                    """
                    SELECT distance_m, actual_sec, day_date FROM transit_telemetry
                    WHERE line_code = ? AND day_type = ?
                      AND distance_m IS NOT NULL AND distance_m >= 200 AND actual_sec >= 60
                    ORDER BY id DESC LIMIT 60
                    """,
                    (line, day_type),
                ).fetchall()
                scope = "velocidade_linha_dia"

            if len(speed_rows) >= min_samples:
                for r in speed_rows:
                    spd = float(r["distance_m"]) / float(r["actual_sec"])
                    # Velocidade plausível de ônibus urbano: 1.0 m/s (~3.6 km/h) a 22 m/s (~79 km/h)
                    if 1.0 <= spd <= 22.0:
                        est_sec = dist_val / spd
                        pairs.append((est_sec, _recency_weight(r["day_date"])))

    if len(pairs) < min_samples:
        return None

    cleaned = _filter_iqr_outliers(pairs)
    med = int(round(_weighted_quantile(cleaned, 0.50)))
    p25 = int(round(_weighted_quantile(cleaned, 0.25)))
    p75 = int(round(_weighted_quantile(cleaned, 0.75)))
    return {
        "median_sec": med,
        "median_min": max(1, int(round(med / 60.0))),
        "p25_min": max(1, int(round(p25 / 60.0))),
        "p75_min": max(1, int(round(p75 / 60.0))),
        "samples": len(cleaned),
        "scope": scope,
    }


def get_empirical_line_factor(line_code: str, default_factor: float = 1.3, min_samples: int = 3) -> float:
    """Calcula fator real (tempo_real / tempo_previsto) da linha com decaimento exponencial (14d) e filtro IQR."""
    line = (line_code or "").strip().upper()[:24]
    if not line:
        return default_factor
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT actual_sec, predicted_sec, day_date FROM transit_telemetry
            WHERE line_code = ? AND predicted_sec IS NOT NULL AND predicted_sec >= 60
            ORDER BY id DESC LIMIT 60
            """,
            (line,),
        ).fetchall()
    if len(rows) < min_samples:
        return default_factor
    pairs = [
        (float(r["actual_sec"]) / float(r["predicted_sec"]), _recency_weight(r["day_date"]))
        for r in rows
    ]
    cleaned = _filter_iqr_outliers(pairs)
    med = _weighted_quantile(cleaned, 0.50)
    return round(max(0.85, min(2.2, med)), 2)


def get_telemetry_summary() -> Dict[str, Any]:
    with connect() as conn:
        total_row = conn.execute("SELECT COUNT(*) AS cnt, COUNT(DISTINCT line_code) AS lines FROM transit_telemetry").fetchone()
        recent_rows = conn.execute(
            """
            SELECT line_code, boarding_stop, arrival_stop, day_type, hour_bucket,
                   predicted_sec, actual_sec, distance_m, day_date
            FROM transit_telemetry
            ORDER BY id DESC LIMIT 100
            """
        ).fetchall()
    return {
        "total_samples": int(total_row["cnt"]) if total_row else 0,
        "distinct_lines": int(total_row["lines"]) if total_row else 0,
        "recent": [dict(r) for r in recent_rows],
    }


# ============================================================================
# Histórico de Viagens Recentes (por usuário, para "planejarVolta")
# ============================================================================
def record_recent_trip(
    user_id: str,
    origin_label: str,
    origin_lat: Optional[float],
    origin_lng: Optional[float],
    dest_label: str,
    dest_lat: Optional[float],
    dest_lng: Optional[float],
    dest_place_id: Optional[str] = None,
    lines_summary: str = "",
) -> None:
    uid = str(user_id or "").strip()
    if not uid:
        return
    now = int(time.time())
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO recent_trips
                (user_id, origin_label, origin_lat, origin_lng, dest_label, dest_lat, dest_lng, dest_place_id, lines_summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                (origin_label or "Origem")[:160],
                origin_lat,
                origin_lng,
                (dest_label or "Destino")[:160],
                dest_lat,
                dest_lng,
                dest_place_id,
                (lines_summary or "")[:120],
                now,
            ),
        )
        # Mantém até 20 viagens recentes por usuário
        conn.execute(
            """
            DELETE FROM recent_trips
            WHERE user_id = ? AND id NOT IN (
                SELECT id FROM recent_trips WHERE user_id = ? ORDER BY id DESC LIMIT 20
            )
            """,
            (uid, uid),
        )
        conn.commit()


def list_recent_trips(user_id: str, limit: int = 5) -> List[Dict[str, Any]]:
    max_items = max(1, min(20, int(limit or 5)))
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT origin_label, origin_lat, origin_lng, dest_label, dest_lat, dest_lng,
                   dest_place_id, lines_summary, created_at
            FROM recent_trips
            WHERE user_id = ?
            ORDER BY id DESC LIMIT ?
            """,
            (str(user_id), max_items),
        ).fetchall()
    return [dict(r) for r in rows]


def get_last_trip(user_id: str) -> Optional[Dict[str, Any]]:
    trips = list_recent_trips(user_id, limit=1)
    return trips[0] if trips else None


# ============================================================================
# Lembretes Agendados / Scheduler Interno (SQLite, custo zero de LLM)
# ============================================================================
def create_reminder_db(
    user_id: str,
    trigger_at: int,
    message: str,
    session_id: Optional[str] = None,
    line_code: str = "",
    stop_name: str = "",
    departure_time: str = "",
) -> Dict[str, Any]:
    uid = str(user_id or "").strip()
    msg = (message or "").strip()[:320]
    if not uid or not msg:
        raise ValueError("Usuário e mensagem do lembrete são obrigatórios.")
    now = int(time.time())
    trig = int(trigger_at)
    if trig < now - 5:
        raise ValueError("O horário do lembrete precisa estar no futuro.")

    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO reminders
                (user_id, session_id, line_code, stop_name, departure_time, message, trigger_at, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                uid,
                str(session_id) if session_id else None,
                (line_code or "").strip()[:24],
                (stop_name or "").strip()[:140],
                (departure_time or "").strip()[:16],
                msg,
                trig,
                now,
            ),
        )
        rem_id = cur.lastrowid
        conn.commit()

    return {
        "id": rem_id,
        "user_id": uid,
        "session_id": session_id,
        "line_code": (line_code or "").strip()[:24],
        "stop_name": (stop_name or "").strip()[:140],
        "departure_time": (departure_time or "").strip()[:16],
        "message": msg,
        "trigger_at": trig,
        "trigger_time_local": fromtimestamp_br(trig).strftime("%H:%M"),
        "status": "pending",
        "created_at": now,
    }


def list_reminders_db(user_id: str, status: str = "pending", limit: int = 20) -> List[Dict[str, Any]]:
    uid = str(user_id or "").strip()
    max_items = max(1, min(50, int(limit or 20)))
    st = (status or "pending").strip().lower()
    with connect() as conn:
        if st == "all":
            rows = conn.execute(
                """
                SELECT id, user_id, session_id, line_code, stop_name, departure_time,
                       message, trigger_at, status, created_at, triggered_at
                FROM reminders
                WHERE user_id = ? AND status != 'cancelled'
                ORDER BY trigger_at DESC LIMIT ?
                """,
                (uid, max_items),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT id, user_id, session_id, line_code, stop_name, departure_time,
                       message, trigger_at, status, created_at, triggered_at
                FROM reminders
                WHERE user_id = ? AND status = ?
                ORDER BY trigger_at ASC LIMIT ?
                """,
                (uid, st, max_items),
            ).fetchall()

    result = []
    for r in rows:
        item = dict(r)
        item["trigger_time_local"] = fromtimestamp_br(int(item["trigger_at"])).strftime("%H:%M")
        result.append(item)
    return result


def cancel_reminder_db(user_id: str, reminder_id: int) -> bool:
    with connect() as conn:
        cur = conn.execute(
            """
            UPDATE reminders
            SET status = 'cancelled'
            WHERE id = ? AND user_id = ? AND status = 'pending'
            """,
            (int(reminder_id), str(user_id)),
        )
        conn.commit()
        return cur.rowcount > 0


def pop_due_reminders_db(now_ts: Optional[int] = None) -> List[Dict[str, Any]]:
    """Seleciona e marca como 'triggered' todos os lembretes vencidos (idempotente, sem disparo duplicado)."""
    now = int(now_ts if now_ts is not None else time.time())
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT id, user_id, session_id, line_code, stop_name, departure_time, message, trigger_at
            FROM reminders
            WHERE status = 'pending' AND trigger_at <= ?
            ORDER BY trigger_at ASC LIMIT 50
            """,
            (now,),
        ).fetchall()
        if not rows:
            return []
        ids = [int(r["id"]) for r in rows]
        placeholders = ",".join("?" for _ in ids)
        conn.execute(
            f"UPDATE reminders SET status = 'triggered', triggered_at = ? WHERE id IN ({placeholders})",
            [now, *ids],
        )
        conn.commit()
    return [dict(r) for r in rows]


# ============================================================================
# Contabilização de Tokens por Usuário e Modelo (SQLite)
# ============================================================================
def record_token_usage_db(
    user_id: str,
    model: str,
    channel: str,
    input_tokens: int,
    output_tokens: int,
    total_tokens: Optional[int] = None,
    session_id: Optional[str] = None,
) -> None:
    inp = max(0, int(input_tokens or 0))
    out = max(0, int(output_tokens or 0))
    tot = max(inp + out, int(total_tokens or 0))
    if tot <= 0:
        return
    now_dt = now_br()
    now_ts = int(now_dt.timestamp())
    day_date = now_dt.strftime("%Y-%m-%d")
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO token_usage
                (user_id, session_id, channel, model, input_tokens, output_tokens, total_tokens, ts, day_date)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(user_id or "anon")[:64],
                str(session_id)[:80] if session_id else None,
                str(channel or "text")[:24],
                str(model or "unknown")[:80],
                inp,
                out,
                tot,
                now_ts,
                day_date,
            ),
        )
        conn.commit()


def get_token_usage_summary_db(days: int = 30) -> Dict[str, Any]:
    """Retorna consumo agregado de tokens (totais, por usuário, por modelo, usuário×modelo e diário)."""
    cutoff = 0 if days <= 0 else int(time.time()) - int(days) * 86400
    where_sql = "WHERE ts >= ?" if cutoff > 0 else ""
    params: Tuple[Any, ...] = (cutoff,) if cutoff > 0 else ()

    with connect() as conn:
        tot_row = conn.execute(
            f"""
            SELECT COUNT(*) AS requests,
                   COALESCE(SUM(input_tokens), 0) AS input_tokens,
                   COALESCE(SUM(output_tokens), 0) AS output_tokens,
                   COALESCE(SUM(total_tokens), 0) AS total_tokens
            FROM token_usage {where_sql}
            """,
            params,
        ).fetchone()

        by_user = conn.execute(
            f"""
            SELECT user_id,
                   COUNT(*) AS requests,
                   COALESCE(SUM(input_tokens), 0) AS input_tokens,
                   COALESCE(SUM(output_tokens), 0) AS output_tokens,
                   COALESCE(SUM(total_tokens), 0) AS total_tokens
            FROM token_usage {where_sql}
            GROUP BY user_id
            ORDER BY total_tokens DESC
            LIMIT 100
            """,
            params,
        ).fetchall()

        by_model = conn.execute(
            f"""
            SELECT model,
                   channel,
                   COUNT(*) AS requests,
                   COALESCE(SUM(input_tokens), 0) AS input_tokens,
                   COALESCE(SUM(output_tokens), 0) AS output_tokens,
                   COALESCE(SUM(total_tokens), 0) AS total_tokens
            FROM token_usage {where_sql}
            GROUP BY model, channel
            ORDER BY total_tokens DESC
            LIMIT 50
            """,
            params,
        ).fetchall()

        by_user_model = conn.execute(
            f"""
            SELECT user_id,
                   model,
                   channel,
                   COUNT(*) AS requests,
                   COALESCE(SUM(input_tokens), 0) AS input_tokens,
                   COALESCE(SUM(output_tokens), 0) AS output_tokens,
                   COALESCE(SUM(total_tokens), 0) AS total_tokens
            FROM token_usage {where_sql}
            GROUP BY user_id, model, channel
            ORDER BY total_tokens DESC
            LIMIT 150
            """,
            params,
        ).fetchall()

        by_day = conn.execute(
            f"""
            SELECT day_date,
                   COUNT(*) AS requests,
                   COALESCE(SUM(input_tokens), 0) AS input_tokens,
                   COALESCE(SUM(output_tokens), 0) AS output_tokens,
                   COALESCE(SUM(total_tokens), 0) AS total_tokens
            FROM token_usage {where_sql}
            GROUP BY day_date
            ORDER BY day_date DESC
            LIMIT 14
            """,
            params,
        ).fetchall()

    return {
        "days": days,
        "totals": dict(tot_row) if tot_row else {"requests": 0, "input_tokens": 0, "output_tokens": 0, "total_tokens": 0},
        "by_user": [dict(r) for r in by_user],
        "by_model": [dict(r) for r in by_model],
        "by_user_model": [dict(r) for r in by_user_model],
        "by_day": [dict(r) for r in by_day],
    }
