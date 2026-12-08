import os
import sqlite3
import time
import unicodedata
from typing import Any, Dict, List, Optional

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSIONS_DIR = os.path.join(BASE_DIR, "sessions")
DB_PATH = os.path.join(SESSIONS_DIR, "acessibus.db")


def _norm_key(text: str) -> str:
    s = "".join(
        ch for ch in unicodedata.normalize("NFD", (text or "").strip().lower())
        if unicodedata.category(ch) != "Mn"
    )
    return " ".join(s.split())


def _connect() -> sqlite3.Connection:
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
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
    return conn


def save_favorite(
    user_id: str,
    alias: str,
    address: str,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    place_id: Optional[str] = None,
) -> Dict[str, Any]:
    alias_clean = (alias or "").strip()
    alias_norm = _norm_key(alias_clean)
    if len(alias_norm) < 2:
        raise ValueError("O apelido do favorito deve ter pelo menos 2 caracteres (ex: Casa, Trabalho, UNISO).")

    now = int(time.time())
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO favorites (user_id, alias_norm, alias, address, lat, lng, place_id, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id, alias_norm) DO UPDATE SET
                alias = excluded.alias,
                address = excluded.address,
                lat = excluded.lat,
                lng = excluded.lng,
                place_id = excluded.place_id,
                updated_at = excluded.updated_at
            """,
            (user_id, alias_norm, alias_clean, address.strip(), lat, lng, place_id, now),
        )
        conn.commit()

    return {
        "alias": alias_clean,
        "address": address.strip(),
        "lat": lat,
        "lng": lng,
        "place_id": place_id,
        "updated_at": now,
    }


def list_favorites(user_id: str) -> List[Dict[str, Any]]:
    with _connect() as conn:
        rows = conn.execute(
            """
            SELECT alias, address, lat, lng, place_id, updated_at
            FROM favorites
            WHERE user_id = ?
            ORDER BY alias COLLATE NOCASE ASC
            """,
            (user_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def find_favorite(user_id: str, query: str) -> Optional[Dict[str, Any]]:
    """Procura favorito pelo apelido normalizado (ex: 'casa', 'minha casa', 'asac')."""
    q = _norm_key(query)
    if not q:
        return None
    # Remove prefixos comuns falados em português ("minha casa", "meu trabalho", "a uniso")
    for prefix in ("minha ", "meu ", "para a ", "para o ", "pra ", "pro ", "a ", "o "):
        if q.startswith(prefix) and len(q) > len(prefix) + 1:
            q = q[len(prefix):].strip()

    with _connect() as conn:
        row = conn.execute(
            """
            SELECT alias, address, lat, lng, place_id, updated_at
            FROM favorites
            WHERE user_id = ? AND alias_norm = ?
            """,
            (user_id, q),
        ).fetchone()
    return dict(row) if row else None


def delete_favorite(user_id: str, alias: str) -> bool:
    alias_norm = _norm_key(alias)
    if not alias_norm:
        return False
    with _connect() as conn:
        cur = conn.execute(
            "DELETE FROM favorites WHERE user_id = ? AND alias_norm = ?",
            (user_id, alias_norm),
        )
        conn.commit()
        return cur.rowcount > 0
