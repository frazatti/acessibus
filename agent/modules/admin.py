import hashlib
import hmac
import json
import logging
import os
import time
from collections import deque
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, Request

# Diretório persistido (montado em volume Docker `agent-data:/app/sessions`)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSIONS_DIR = os.path.join(BASE_DIR, "sessions")
RUNTIME_ENV_PATH = os.path.join(SESSIONS_DIR, "runtime_env.json")
USERS_PATH = os.path.join(BASE_DIR, "users.json")

ADMIN_TOKEN_MIN_LEN = 16
ADMIN_FAILS_PER_MIN = 8

# Variáveis permitidas para leitura/edição via painel admin
MANAGED_ENV_KEYS = {
    "TEXT_MODEL": {"secret": False, "default": "gemini-2.5-flash", "label": "Modelo de Texto (Chat)"},
    "AUDIO_MODEL": {"secret": False, "default": "gemini-3.1-flash-live-preview", "label": "Modelo de Áudio (Live)"},
    "GOOGLE_API_KEY": {"secret": True, "default": "", "label": "Google Gemini API Key"},
    "GOOGLE_MAPS_KEY": {"secret": True, "default": "", "label": "Google Maps API Key"},
    "PROXIMITY_ALERT_METERS": {"secret": False, "default": "300", "label": "Distância Alerta Proximidade (m)"},
    "ARRIVAL_ALERT_METERS": {"secret": False, "default": "50", "label": "Distância Alerta Chegada (m)"},
    "ROUTES_TRAFFIC_AWARE": {"secret": False, "default": "false", "label": "Trânsito ao vivo no statusViagem (true=Pro / false=Essentials)"},
    "MAINTENANCE_MODE": {"secret": False, "default": "false", "label": "Modo Manutenção (true/false)"},
}

_admin_fails: Dict[str, Any] = {"count": 0, "reset_at": 0.0}
_audit_log: deque = deque(maxlen=100)
_app_logs: deque = deque(maxlen=150)


def record_app_log(level: str, source: str, message: str) -> None:
    lvl = (level or "INFO").upper()
    if lvl not in ("INFO", "WARN", "ERROR"):
        lvl = "INFO"
    _app_logs.appendleft({
        "ts": int(time.time()),
        "level": lvl,
        "source": str(source)[:40],
        "message": str(message)[:600],
    })


def list_app_logs(level: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    max_items = max(1, min(150, int(limit or 100)))
    lvl = (level or "ALL").upper()
    items = list(_app_logs)
    if lvl in ("INFO", "WARN", "ERROR"):
        items = [x for x in items if x["level"] == lvl]
    return items[:max_items]


class _AdminLogHandler(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno < logging.WARNING:
            return
        lvl = "ERROR" if record.levelno >= logging.ERROR else "WARN"
        record_app_log(lvl, record.name, self.format(record))


def install_log_capture() -> None:
    root = logging.getLogger()
    if not any(isinstance(h, _AdminLogHandler) for h in root.handlers):
        handler = _AdminLogHandler()
        handler.setFormatter(logging.Formatter("%(message)s"))
        root.addHandler(handler)


def _sha256_bytes(text: str) -> bytes:
    return hashlib.sha256(text.encode("utf-8")).digest()


def _get_admin_token() -> str:
    return (os.getenv("ADMIN_TOKEN") or "").strip()


def is_admin_enabled() -> bool:
    return len(_get_admin_token()) >= ADMIN_TOKEN_MIN_LEN


def require_admin(request: Request) -> str:
    """Valida Authorization: Bearer <ADMIN_TOKEN> com comparação em tempo constante e rate limit."""
    token = _get_admin_token()
    if len(token) < ADMIN_TOKEN_MIN_LEN:
        raise HTTPException(
            status_code=503,
            detail=f"Painel admin desativado: defina ADMIN_TOKEN (>= {ADMIN_TOKEN_MIN_LEN} caracteres) no .env.",
        )

    now = time.time()
    if now >= _admin_fails["reset_at"]:
        _admin_fails["count"] = 0
        _admin_fails["reset_at"] = now + 60.0

    if _admin_fails["count"] >= ADMIN_FAILS_PER_MIN:
        raise HTTPException(status_code=429, detail="Muitas tentativas inválidas. Aguarde 1 minuto.")

    auth = request.headers.get("authorization", "")
    parts = auth.split(" ", 1)
    provided = parts[1].strip() if len(parts) == 2 and parts[0].lower() == "bearer" else ""

    if not provided or not hmac.compare_digest(_sha256_bytes(provided), _sha256_bytes(token)):
        _admin_fails["count"] += 1
        raise HTTPException(status_code=401, detail="Token administrativo inválido ou ausente.")

    return request.client.host if request.client else "unknown"


def record_audit(action: str, detail: str = "", ip: str = "unknown") -> None:
    _audit_log.appendleft({
        "ts": int(time.time()),
        "action": action,
        "detail": detail,
        "ip": ip,
    })


def list_audit() -> List[Dict[str, Any]]:
    return list(_audit_log)


def mask_secret(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 6:
        return "*" * len(value)
    return f"{'*' * 8}{value[-4:]}"


def load_runtime_env() -> Dict[str, str]:
    """Carrega overrides persistidos no volume e aplica em os.environ."""
    if not os.path.exists(RUNTIME_ENV_PATH):
        return {}
    try:
        with open(RUNTIME_ENV_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        applied: Dict[str, str] = {}
        for k, v in data.items():
            if k in MANAGED_ENV_KEYS and isinstance(v, str) and v != "":
                os.environ[k] = v
                applied[k] = v
        return applied
    except Exception as e:
        print(f"Aviso: falha ao carregar runtime_env.json: {e}", flush=True)
        return {}


def save_runtime_env(updates: Dict[str, str]) -> Dict[str, str]:
    """Valida, aplica em os.environ e persiste overrides em runtime_env.json."""
    os.makedirs(SESSIONS_DIR, exist_ok=True)
    current: Dict[str, str] = {}
    if os.path.exists(RUNTIME_ENV_PATH):
        try:
            with open(RUNTIME_ENV_PATH, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, dict):
                    current = loaded
        except Exception:
            current = {}

    changed: Dict[str, str] = {}
    for key, raw_val in updates.items():
        if key not in MANAGED_ENV_KEYS:
            continue
        val = str(raw_val).strip()
        # Para campos secretos, string vazia ou mascarada (começando com ****) mantém valor atual
        if MANAGED_ENV_KEYS[key]["secret"] and (val == "" or val.startswith("****")):
            continue
        if key in ("PROXIMITY_ALERT_METERS", "ARRIVAL_ALERT_METERS"):
            try:
                num = int(float(val))
                if num < 10 or num > 5000:
                    raise ValueError()
                val = str(num)
            except ValueError:
                raise HTTPException(status_code=400, detail=f"{key} deve ser um número entre 10 e 5000.")
        if key in ("MAINTENANCE_MODE", "ROUTES_TRAFFIC_AWARE"):
            val = "true" if val.lower() in ("true", "1", "yes", "on") else "false"

        os.environ[key] = val
        current[key] = val
        changed[key] = mask_secret(val) if MANAGED_ENV_KEYS[key]["secret"] else val

    with open(RUNTIME_ENV_PATH, "w", encoding="utf-8") as f:
        json.dump(current, f, indent=2, ensure_ascii=False)

    return changed


def get_managed_env_view() -> List[Dict[str, Any]]:
    items = []
    for key, meta in MANAGED_ENV_KEYS.items():
        val = os.getenv(key, meta["default"])
        items.append({
            "key": key,
            "label": meta["label"],
            "secret": meta["secret"],
            "value": mask_secret(val) if meta["secret"] else val,
            "configured": bool(val),
        })
    return items


def is_maintenance_mode() -> bool:
    return (os.getenv("MAINTENANCE_MODE", "false") or "false").lower() == "true"


def get_alert_distances() -> tuple[float, float]:
    try:
        prox = float(os.getenv("PROXIMITY_ALERT_METERS", "300"))
    except ValueError:
        prox = 300.0
    try:
        arr = float(os.getenv("ARRIVAL_ALERT_METERS", "50"))
    except ValueError:
        arr = 50.0
    return prox, arr


def list_users() -> List[Dict[str, str]]:
    if not os.path.exists(USERS_PATH):
        return []
    with open(USERS_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    return [
        {"username": u.get("username", ""), "name": u.get("name", "")}
        for u in data.get("users", [])
    ]


def add_user(username: str, name: str, password: str) -> None:
    username = username.strip()
    name = name.strip()
    if len(username) < 2 or len(name) < 2 or len(password) < 4:
        raise HTTPException(status_code=400, detail="Usuário, nome (mín 2) e senha (mín 4) são obrigatórios.")

    data = {"users": []}
    if os.path.exists(USERS_PATH):
        with open(USERS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

    users = data.get("users", [])
    if any(u.get("username") == username for u in users):
        raise HTTPException(status_code=409, detail=f"Usuário '{username}' já existe.")

    users.append({
        "username": username,
        "name": name,
        "password_hash": hashlib.sha256(password.encode("utf-8")).hexdigest(),
    })
    data["users"] = users
    with open(USERS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)


def delete_user(username: str) -> bool:
    if not os.path.exists(USERS_PATH):
        return False
    with open(USERS_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    users = data.get("users", [])
    filtered = [u for u in users if u.get("username") != username]
    if len(filtered) == len(users):
        return False
    data["users"] = filtered
    with open(USERS_PATH, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    return True
