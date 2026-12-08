import time
import unicodedata
from typing import Any, Dict, List, Optional
from modules.db import connect as _connect


def _norm_key(text: str) -> str:
    s = "".join(
        ch for ch in unicodedata.normalize("NFD", (text or "").strip().lower())
        if unicodedata.category(ch) != "Mn"
    )
    return " ".join(s.split())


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
