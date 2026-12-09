import json
import os
import time
from datetime import datetime
from typing import Any, Dict, List
from modules.db import connect, SESSIONS_DIR

BASE_SESSIONS_DIR = SESSIONS_DIR


def _legacy_history_path(user_id: str, session_id: str) -> str:
    return os.path.join(BASE_SESSIONS_DIR, user_id, session_id, "history.json")


def _import_legacy_session(user_id: str, session_id: str) -> Dict[str, Any]:
    """Importa histórico antigo em JSON para o SQLite na primeira leitura (migração transparente)."""
    file_path = _legacy_history_path(user_id, session_id)
    if not os.path.exists(file_path):
        return {"messages": [], "state": {}}

    try:
        with open(file_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        return {"messages": [], "state": {}}

    if isinstance(raw, list):
        messages = raw
        state = {}
    elif isinstance(raw, dict):
        messages = raw.get("messages", [])
        state = raw.get("state", {})
    else:
        return {"messages": [], "state": {}}

    now = int(time.time())
    try:
        with connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO sessions (user_id, session_id, state_json, updated_at)
                VALUES (?, ?, ?, ?)
                """,
                (user_id, session_id, json.dumps(state, ensure_ascii=False), now),
            )
            for m in messages:
                conn.execute(
                    """
                    INSERT INTO messages (user_id, session_id, user_msg, agent_msg, ts)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        user_id,
                        session_id,
                        str(m.get("user", "")),
                        str(m.get("agent", "")),
                        str(m.get("timestamp") or datetime.now().isoformat()),
                    ),
                )
            conn.commit()
    except Exception as e:
        print(f"[Persistence] Aviso ao migrar sessão legada para SQLite: {e}", flush=True)

    return {"messages": messages, "state": state}


def save_interaction(user_id: str, session_id: str, user_msg: str, agent_msg: str, current_state: dict) -> None:
    now_iso = datetime.now().isoformat()
    now_ts = int(time.time())
    state_json = json.dumps(current_state or {}, ensure_ascii=False, default=str)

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
        conn.execute(
            """
            INSERT INTO messages (user_id, session_id, user_msg, agent_msg, ts)
            VALUES (?, ?, ?, ?, ?)
            """,
            (str(user_id), str(session_id), str(user_msg or ""), str(agent_msg or ""), now_iso),
        )
        conn.commit()


def load_session_history(user_id: str, session_id: str) -> Dict[str, Any]:
    uid = str(user_id)
    sid = str(session_id)
    with connect() as conn:
        sess_row = conn.execute(
            "SELECT state_json FROM sessions WHERE user_id = ? AND session_id = ?",
            (uid, sid),
        ).fetchone()
        msg_rows = conn.execute(
            "SELECT user_msg, agent_msg, ts FROM messages WHERE user_id = ? AND session_id = ? ORDER BY id ASC",
            (uid, sid),
        ).fetchall()

    if sess_row is None and not msg_rows:
        return _import_legacy_session(uid, sid)

    state: Dict[str, Any] = {}
    if sess_row and sess_row["state_json"]:
        try:
            loaded_state = json.loads(sess_row["state_json"])
            if isinstance(loaded_state, dict):
                state = loaded_state
        except Exception:
            state = {}

    messages: List[Dict[str, Any]] = [
        {
            "timestamp": r["ts"],
            "user": r["user_msg"],
            "agent": r["agent_msg"],
        }
        for r in msg_rows
    ]
    return {"messages": messages, "state": state}
