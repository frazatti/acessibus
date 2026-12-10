from contextlib import asynccontextmanager
import csv
import io
from fastapi import FastAPI, WebSocket, Request, Response, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
from starlette.background import BackgroundTask
import tempfile
import uvicorn
import asyncio
from modules import process_text_message, process_audio_stream, inject_mock_gps
from modules.time_utils import now_br
from modules.admin import (
    require_admin,
    record_audit,
    list_audit,
    record_app_log,
    list_app_logs,
    install_log_capture,
    get_latency_stats,
    get_managed_env_view,
    save_runtime_env,
    is_maintenance_mode,
    is_registration_enabled,
    is_auth_required,
    require_user_token,
    create_login_session,
    remove_login_session,
    get_login_session_token,
    LOGIN_COOKIE,
    maybe_require_user_token,
    change_user_password,
    get_alert_distances,
    list_users,
    add_user,
    register_public_user,
    verify_user_credentials,
    delete_user,
)
from modules.db import (
    cancel_reminder_db,
    count_persisted_sessions_db,
    create_auth_token,
    create_backup_file,
    create_reminder_db,
    get_telemetry_summary,
    get_token_usage_summary_db,
    init_db,
    list_reminders_db,
    pop_due_reminders_db,
    prune_old_sessions_db,
    record_transit_observation,
    save_session_state_only,
    verify_auth_token,
)
from models import ChatRequest
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Union
import os
import math
import time

START_TIME = time.time()
install_log_capture()
init_db()
_pruned = prune_old_sessions_db(days=30)
record_app_log("INFO", "startup", f"Backend AcessiBus iniciado (SQLite WAL ativo; {_pruned} sessões antigas limpas).")


async def _reminder_scheduler_loop():
    """Scheduler leve em background (0 tokens de LLM): dispara lembretes vencidos a cada 15s."""
    while True:
        try:
            due_list = await asyncio.to_thread(pop_due_reminders_db)
            if due_list:
                from modules.runner import active_audio_sessions, active_sessions
                for rem in due_list:
                    delivered_live = False
                    target_sid = rem.get("session_id")
                    if target_sid and target_sid in active_audio_sessions:
                        delivered_live = await inject_mock_gps(target_sid, f"Lembrete de saída: {rem['message']}")
                    else:
                        # Procura qualquer sessão de áudio ativa pertencente ao mesmo usuário
                        for sid, sess in list(active_sessions.items()):
                            st = sess.state if sess and sess.state else {}
                            if str(st.get("_user_id") or "") == str(rem["user_id"]) and sid in active_audio_sessions:
                                delivered_live = await inject_mock_gps(sid, f"Lembrete de saída: {rem['message']}")
                                if delivered_live:
                                    break
                    status_txt = "entregue na voz ativa" if delivered_live else "marcado como disparado (pronto p/ notificação/polling)"
                    record_app_log("INFO", "reminder", f"Lembrete #{rem['id']} ({rem['user_id']}): {rem['message'][:120]} [{status_txt}]")
        except asyncio.CancelledError:
            break
        except Exception as e:
            print(f"[Scheduler] Erro ao verificar lembretes: {e}", flush=True)
        await asyncio.sleep(15)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    scheduler_task = asyncio.create_task(_reminder_scheduler_loop())

    async def _warmup():
        try:
            from modules.urbes import warmup_urbes_index
            count = await asyncio.to_thread(warmup_urbes_index)
            record_app_log("INFO", "startup", f"Índice da Urbes pré-aquecido ({count} entradas em memória).")
        except Exception as e:
            print(f"[Warmup] Aviso ao pré-aquecer Urbes: {e}", flush=True)

    warmup_task = asyncio.create_task(_warmup())
    try:
        yield
    finally:
        scheduler_task.cancel()
        warmup_task.cancel()
        for t in (scheduler_task, warmup_task):
            try:
                await t
            except asyncio.CancelledError:
                pass
        try:
            from acessibus.agent import aclose_http_client
            await aclose_http_client()
        except Exception:
            pass


# Define que o limitador de requisições rastreará o IP dos usuários
limiter = Limiter(key_func=get_remote_address)
app = FastAPI(lifespan=_lifespan)

# Ativa Pydantic Logfire (OpenTelemetry) automaticamente se LOGFIRE_TOKEN estiver configurado
from modules.observability import is_logfire_enabled, setup_observability
setup_observability(app)

_raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "https://acessibus.org,http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000",
).strip()
_allowed_origins = ["*"] if _raw_origins == "*" else [o.strip() for o in _raw_origins.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins,
    allow_credentials=_allowed_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configura as respostas padrão de erro do FastAPI caso um limite seja atingido
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

@app.get("/health")
async def health():
    from modules.runner import active_audio_sessions
    return {
        "status": "ok",
        "maintenance": is_maintenance_mode(),
        "active_audio_sessions": len(active_audio_sessions),
        "uptime_sec": int(time.time() - START_TIME),
        "text_model": os.getenv("TEXT_MODEL", "gemini-2.5-flash"),
        "audio_model": os.getenv("AUDIO_MODEL", "gemini-3.1-flash-live-preview"),
    }


# ============================================================================
# Backoffice Operacional (UI estática em /backoffice e API protegida em /backoffice/*)
# ============================================================================
BACKOFFICE_UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "backoffice")


@app.get("/backoffice")
async def backoffice_redirect():
    return RedirectResponse(url="/backoffice/")


@app.get("/backoffice/")
async def backoffice_index():
    return FileResponse(os.path.join(BACKOFFICE_UI_DIR, "index.html"), media_type="text/html")


@app.get("/backoffice/backoffice.css")
async def backoffice_css():
    return FileResponse(os.path.join(BACKOFFICE_UI_DIR, "backoffice.css"), media_type="text/css")


@app.get("/backoffice/backoffice.js")
async def backoffice_js():
    return FileResponse(os.path.join(BACKOFFICE_UI_DIR, "backoffice.js"), media_type="application/javascript")


@app.get("/backoffice/overview")
async def admin_overview(request: Request):
    require_admin(request)
    from modules.runner import active_audio_sessions, active_sessions
    from modules.maps_cache import get_cache_stats

    telemetry = get_telemetry_summary()
    tokens_30d = get_token_usage_summary_db(days=30)
    return {
        "ok": True,
        "uptime_sec": int(time.time() - START_TIME),
        "maintenance": is_maintenance_mode(),
        "allow_registration": is_registration_enabled(),
        "require_auth": is_auth_required(),
        "logfire_enabled": is_logfire_enabled(),
        "active_audio_sessions": len(active_audio_sessions),
        "active_sessions": len(active_sessions),
        "persisted_sessions": count_persisted_sessions_db(),
        "users_count": len(list_users()),
        "telemetry_samples": telemetry["total_samples"],
        "telemetry_lines": telemetry["distinct_lines"],
        "tokens_30d_total": tokens_30d["totals"]["total_tokens"],
        "tokens_30d_requests": tokens_30d["totals"]["requests"],
        "latencies": get_latency_stats(),
        "text_model": os.getenv("TEXT_MODEL", "gemini-2.5-flash"),
        "audio_model": os.getenv("AUDIO_MODEL", "gemini-3.1-flash-live-preview"),
        "maps_cache": get_cache_stats(),
    }


@app.get("/backoffice/env")
async def admin_get_env(request: Request):
    require_admin(request)
    return {"items": get_managed_env_view()}


class EnvUpdateRequest(BaseModel):
    updates: dict[str, str]


@app.post("/backoffice/env")
async def admin_update_env(request: Request, payload: EnvUpdateRequest):
    ip = require_admin(request)
    changed = save_runtime_env(payload.updates)
    if "LOGFIRE_TOKEN" in changed and not is_logfire_enabled():
        setup_observability(app)
    from acessibus.agent import reload_agent_config
    reloaded = reload_agent_config()
    record_audit("update-env", ", ".join(f"{k}={v}" for k, v in changed.items()) or "sem alterações", ip)
    return {"ok": True, "changed": changed, "reloaded": reloaded, "items": get_managed_env_view()}


@app.get("/backoffice/sessions")
async def admin_sessions(request: Request):
    require_admin(request)
    from modules.runner import active_audio_sessions, active_sessions
    items = []
    for sid, sess in active_sessions.items():
        state = sess.state if sess and sess.state else {}
        items.append({
            "session_id": sid,
            "audio_connected": sid in active_audio_sessions,
            "user_lat": state.get("user_lat"),
            "user_lng": state.get("user_lng"),
            "target_lat": state.get("target_lat"),
            "target_lng": state.get("target_lng"),
        })
    return {"sessions": items}


class AdminInjectRequest(BaseModel):
    message: str


@app.post("/backoffice/sessions/{session_id}/inject")
async def admin_inject_session(request: Request, session_id: str, payload: AdminInjectRequest):
    ip = require_admin(request)
    ok = await inject_mock_gps(session_id, payload.message)
    if not ok:
        raise HTTPException(status_code=404, detail="Sessão de áudio não encontrada ou inativa.")
    record_audit("inject-gps", f"{session_id}: {payload.message[:60]}", ip)
    return {"ok": True}


@app.get("/backoffice/users")
async def admin_get_users(request: Request):
    require_admin(request)
    return {"users": list_users(), "allow_registration": is_registration_enabled()}


class CreateUserRequest(BaseModel):
    username: str
    name: str
    password: str


@app.post("/backoffice/users")
async def admin_create_user(request: Request, payload: CreateUserRequest):
    ip = require_admin(request)
    add_user(payload.username, payload.name, payload.password)
    record_audit("create-user", payload.username, ip)
    return {"ok": True, "users": list_users()}


@app.delete("/backoffice/users/{username}")
async def admin_delete_user(request: Request, username: str):
    ip = require_admin(request)
    removed = delete_user(username)
    if not removed:
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")
    record_audit("delete-user", username, ip)
    return {"ok": True, "users": list_users()}


class MaintenanceRequest(BaseModel):
    enabled: bool


@app.post("/backoffice/maintenance")
async def admin_maintenance(request: Request, payload: MaintenanceRequest):
    ip = require_admin(request)
    save_runtime_env({"MAINTENANCE_MODE": "true" if payload.enabled else "false"})
    record_audit("maintenance", "on" if payload.enabled else "off", ip)
    return {"ok": True, "maintenance": is_maintenance_mode()}


@app.post("/backoffice/registration")
async def admin_registration(request: Request, payload: MaintenanceRequest):
    ip = require_admin(request)
    save_runtime_env({"ALLOW_REGISTRATION": "true" if payload.enabled else "false"})
    record_audit("allow-registration", "on" if payload.enabled else "off", ip)
    return {"ok": True, "allow_registration": is_registration_enabled()}


@app.post("/backoffice/require-auth")
async def admin_require_auth(request: Request, payload: MaintenanceRequest):
    ip = require_admin(request)
    save_runtime_env({"REQUIRE_AUTH": "true" if payload.enabled else "false"})
    record_audit("require-auth", "on" if payload.enabled else "off", ip)
    return {"ok": True, "require_auth": is_auth_required()}


@app.get("/backoffice/backup")
async def admin_backup(request: Request):
    ip = require_admin(request)
    fd, tmp_path = tempfile.mkstemp(prefix="acessibus-backup-", suffix=".db")
    os.close(fd)
    create_backup_file(tmp_path)
    filename = f"acessibus-backup-{now_br().strftime('%Y%m%d-%H%M')}.db"
    record_audit("backup-db", filename, ip)
    return FileResponse(
        tmp_path,
        media_type="application/octet-stream",
        filename=filename,
        background=BackgroundTask(lambda p=tmp_path: os.path.exists(p) and os.remove(p)),
    )


@app.post("/backoffice/cache/clear")
async def admin_clear_cache(request: Request):
    ip = require_admin(request)
    from modules.urbes import clear_urbes_cache
    from modules.maps_cache import clear_maps_cache
    clear_urbes_cache()
    clear_maps_cache()
    record_audit("clear-cache", "Urbes + Maps caches limpos", ip)
    return {"ok": True}


@app.get("/backoffice/telemetry")
async def admin_telemetry(request: Request):
    require_admin(request)
    return get_telemetry_summary()


@app.get("/backoffice/telemetry/csv")
async def admin_telemetry_csv(request: Request):
    ip = require_admin(request)
    from modules.db import connect as db_connect
    with db_connect() as conn:
        rows = conn.execute(
            """
            SELECT line_code, boarding_stop, arrival_stop, day_type, hour_bucket,
                   predicted_sec, actual_sec, distance_m, day_date
            FROM transit_telemetry
            ORDER BY id DESC LIMIT 5000
            """
        ).fetchall()
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([
        "line_code", "boarding_stop", "arrival_stop", "day_type", "hour_bucket",
        "predicted_sec", "actual_sec", "distance_m", "day_date",
    ])
    for r in rows:
        writer.writerow([
            r["line_code"], r["boarding_stop"], r["arrival_stop"], r["day_type"], r["hour_bucket"],
            r["predicted_sec"] if r["predicted_sec"] is not None else "",
            r["actual_sec"],
            r["distance_m"] if r["distance_m"] is not None else "",
            r["day_date"],
        ])
    filename = f"acessibus-telemetry-{now_br().strftime('%Y%m%d')}.csv"
    record_audit("export-telemetry-csv", f"{filename} ({len(rows)} linhas)", ip)
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.post("/backoffice/restart")
async def admin_restart(request: Request):
    ip = require_admin(request)
    record_audit("restart", "Reinício solicitado via painel admin", ip)
    loop = asyncio.get_running_loop()
    loop.call_later(0.3, os._exit, 0)
    return {"ok": True, "restarting": True}


@app.get("/backoffice/audit")
async def admin_audit(request: Request):
    require_admin(request)
    return {"events": list_audit()}


@app.get("/backoffice/logs")
async def admin_logs(request: Request, level: str = "ALL", limit: int = 100):
    require_admin(request)
    return {"logs": list_app_logs(level=level, limit=limit)}


@app.get("/backoffice/tokens")
async def backoffice_tokens(request: Request, days: int = 30):
    require_admin(request)
    summary = get_token_usage_summary_db(days=days)
    summary["logfire_enabled"] = is_logfire_enabled()
    return summary


# ============================================================================
# API de Locais Favoritos (SQLite em sessions/acessibus.db)
# ============================================================================
class FavoriteRequest(BaseModel):
    alias: str
    address: str
    lat: Optional[float] = None
    lng: Optional[float] = None
    place_id: Optional[str] = None


@app.get("/favorites/{userID}")
async def get_favorites(request: Request, userID: str):
    maybe_require_user_token(request, expected_user_id=userID)
    from modules.favorites import list_favorites
    return {"favorites": list_favorites(userID)}


@app.post("/favorites/{userID}")
async def upsert_favorite(request: Request, userID: str, payload: FavoriteRequest):
    maybe_require_user_token(request, expected_user_id=userID)
    from modules.favorites import save_favorite
    try:
        saved = save_favorite(
            user_id=userID,
            alias=payload.alias,
            address=payload.address,
            lat=payload.lat,
            lng=payload.lng,
            place_id=payload.place_id,
        )
        return {"ok": True, "favorite": saved}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/favorites/{userID}/{alias}")
async def remove_favorite(request: Request, userID: str, alias: str):
    maybe_require_user_token(request, expected_user_id=userID)
    from modules.favorites import delete_favorite
    removed = delete_favorite(userID, alias)
    if not removed:
        raise HTTPException(status_code=404, detail="Favorito não encontrado.")
    return {"ok": True}


# ============================================================================
# API de Lembretes / Scheduler Interno (SQLite em sessions/acessibus.db)
# ============================================================================
class ReminderCreateRequest(BaseModel):
    message: str
    trigger_at: Optional[int] = None
    minutes_from_now: Optional[int] = None
    line_code: str = ""
    stop_name: str = ""
    departure_time: str = ""
    session_id: Optional[str] = None


@app.get("/reminders/{userID}")
async def get_reminders(request: Request, userID: str, status: str = "pending"):
    maybe_require_user_token(request, expected_user_id=userID)
    return {"reminders": list_reminders_db(userID, status=status)}


@app.post("/reminders/{userID}")
async def create_reminder(request: Request, userID: str, payload: ReminderCreateRequest):
    maybe_require_user_token(request, expected_user_id=userID)
    trig = payload.trigger_at
    if trig is None:
        if payload.minutes_from_now is None or payload.minutes_from_now < 1:
            raise HTTPException(status_code=400, detail="Informe trigger_at (epoch) ou minutes_from_now (>= 1).")
        trig = int(time.time()) + int(payload.minutes_from_now) * 60
    try:
        created = create_reminder_db(
            user_id=userID,
            trigger_at=trig,
            message=payload.message,
            session_id=payload.session_id,
            line_code=payload.line_code,
            stop_name=payload.stop_name,
            departure_time=payload.departure_time,
        )
        return {"ok": True, "reminder": created}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/reminders/{userID}/{reminder_id}")
async def cancel_reminder(request: Request, userID: str, reminder_id: int):
    maybe_require_user_token(request, expected_user_id=userID)
    removed = cancel_reminder_db(userID, reminder_id)
    if not removed:
        raise HTTPException(status_code=404, detail="Lembrete pendente não encontrado.")
    return {"ok": True}


@app.post("/chat")
# Aplica limite de requisições por IP (ex: 5 requisições por minuto) para evitar abusos
@limiter.limit("5/minute") 
async def chat(request: Request, payload: ChatRequest):
    maybe_require_user_token(request, expected_user_id=payload.userID)
    if is_maintenance_mode():
        raise HTTPException(status_code=503, detail="AcessiBus em manutenção no momento. Tente novamente em instantes.")
    # Redireciona o payload para o processador responsável apenas pelas respostas textuais
    try:
        resposta = await process_text_message(payload)
        return {"response": resposta}
    except Exception as e:
        record_app_log("ERROR", "chat", f"Erro no /chat ({payload.sessionID}): {e}")
        raise

class MockGpsRequest(BaseModel):
    sessionID: str
    message: str

@app.post("/mock-gps")
async def mock_gps(payload: MockGpsRequest):
    sucesso = await inject_mock_gps(payload.sessionID, payload.message)
    if sucesso:
        return {"status": "ok", "detail": "Mock injetado com sucesso na stream de áudio."}
    else:
        raise HTTPException(status_code=404, detail="Sessão de áudio não encontrada ou inativa.")

class LoginRequest(BaseModel):
    username: str
    password: str


class RegisterRequest(BaseModel):
    username: str
    name: str
    password: str


@app.get("/auth/config")
async def auth_config():
    return {
        "allow_registration": is_registration_enabled(),
        "require_auth": is_auth_required(),
    }


@app.get("/auth/me")
async def auth_me(request: Request):
    claims = require_user_token(request)
    return {
        "authenticated": True,
        "user": {
            "username": claims.get("sub"),
            "name": claims.get("name"),
        },
        "exp": claims.get("exp"),
    }


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


@app.post("/auth/change-password")
@limiter.limit("5/minute")
async def auth_change_password(request: Request, payload: ChangePasswordRequest):
    claims = require_user_token(request)
    username = str(claims.get("sub") or "")
    change_user_password(username, payload.current_password, payload.new_password)
    ip = request.client.host if request.client else "unknown"
    record_audit("change-password", username, ip)
    return {"ok": True, "detail": "Senha alterada com sucesso."}


@app.post("/register")
@limiter.limit("5/minute")
async def register(request: Request, payload: RegisterRequest):
    if not is_registration_enabled():
        raise HTTPException(
            status_code=403,
            detail="O cadastro de novas contas está desabilitado no momento pelo administrador.",
        )

    user = register_public_user(payload.username, payload.name, payload.password)
    ip = request.client.host if request.client else "unknown"
    record_audit("public-register", user["username"], ip)
    record_app_log("INFO", "auth", f"Nova conta cadastrada: {user['username']}")

    token = create_auth_token(user["username"], user["name"])
    return {
        "status": "success",
        "token": token,
        "user": {
            "name": user["name"],
            "username": user["username"],
        },
    }


@app.post("/login")
@limiter.limit("10/minute")
async def login(request: Request, payload: LoginRequest, response: Response):
    user = verify_user_credentials(payload.username, payload.password)
    if user:
        token = create_auth_token(user["username"], user["name"])
        session_id = create_login_session(request.cookies.get(LOGIN_COOKIE, ""), token)
        response.set_cookie(
            LOGIN_COOKIE, session_id, httponly=True, samesite="lax",
            secure=request.url.scheme == "https",
        )
        response.headers["Cache-Control"] = "no-store"
        return {
            "status": "success",
            "token": token,
            "user": {
                "name": user["name"],
                "username": user["username"],
            },
        }
    raise HTTPException(status_code=401, detail="Credenciais inválidas.")


@app.get("/session")
async def get_login_session(request: Request, response: Response):
    claims = verify_auth_token(get_login_session_token(request.cookies.get(LOGIN_COOKIE, "")))
    if not claims:
        raise HTTPException(status_code=401, detail="Sessão expirada.")
    response.headers["Cache-Control"] = "no-store"
    return {"user": {"username": claims["sub"], "name": claims["name"]}}


@app.post("/logout", status_code=204)
async def logout(request: Request, response: Response):
    remove_login_session(request.cookies.get(LOGIN_COOKIE, ""))
    response.delete_cookie(LOGIN_COOKIE)


def haversine(lat1, lon1, lat2, lon2):
    R = 6371000  # Raio da Terra em metros
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))

class PositionRequest(BaseModel):
    sessionID: str
    userID: str = "admin"
    lat: float
    lng: float
    heading: Optional[float] = None
    gpsHeading: Optional[float] = None
    accuracy: Optional[float] = None
    targetLat: Optional[float] = None
    targetLng: Optional[float] = None

@app.post("/update-position")
async def update_position(request: Request, payload: PositionRequest):
    maybe_require_user_token(request, expected_user_id=payload.userID)
    if payload.lat == 0 and payload.lng == 0:
        return {"status": "ignored", "detail": "Coordenadas GPS ainda não disponíveis."}

    target_lat = payload.targetLat
    target_lng = payload.targetLng
    target_stop_name = "ponto de descida"
    active_state = None
    loaded_from_memory = False

    # 1. Busca destino e estado na sessão de áudio ativa em memória
    try:
        from modules.runner import active_sessions, record_user_telemetry
        active_session = active_sessions.get(payload.sessionID)
        if active_session and active_session.state is not None:
            active_state = active_session.state
            record_user_telemetry(
                active_state,
                payload.lat,
                payload.lng,
                heading=payload.heading,
                gps_heading=payload.gpsHeading,
                accuracy=payload.accuracy,
            )
            if "target_lat" in active_state and "target_lng" in active_state:
                target_lat = active_state["target_lat"]
                target_lng = active_state["target_lng"]
                target_stop_name = active_state.get("target_stop_name", target_stop_name)
                loaded_from_memory = True
    except Exception as e:
        print(f"Erro ao buscar destino em memória ativa: {e}", flush=True)

    # 2. Se não estiver na memória, busca no histórico persistido em disco
    if not loaded_from_memory:
        try:
            from modules.persistence import load_session_history
            saved_data = load_session_history(payload.userID, payload.sessionID)
            if isinstance(saved_data, dict) and "state" in saved_data:
                state = saved_data["state"]
                if "target_lat" in state and "target_lng" in state:
                    target_lat = state["target_lat"]
                    target_lng = state["target_lng"]
                    target_stop_name = state.get("target_stop_name", target_stop_name)
        except Exception as e:
            print(f"Erro ao buscar destino persistido em disco: {e}", flush=True)

    # Sem destino definido na sessão nem no DevTools -> apenas atualiza posição do usuário
    if target_lat is None or target_lng is None or (target_lat == 0 and target_lng == 0):
        return {"status": "no_target", "detail": "Posição atualizada; aguardando destino de rota."}

    distancia = haversine(payload.lat, payload.lng, target_lat, target_lng)
    proximity_meters, arrival_meters = get_alert_distances()

    # Raio dinâmico pela velocidade do ônibus (~35s de antecedência no estágio 1 e ~10s no estágio 2)
    speed_ms = 0.0
    if active_state is not None:
        raw_speed = active_state.get("speed_ms")
        speed_ts = float(active_state.get("speed_ts") or 0)
        if raw_speed is not None and (time.time() - speed_ts) <= 30.0:
            speed_ms = max(0.0, float(raw_speed))

    effective_proximity = min(900.0, max(proximity_meters, speed_ms * 35.0))
    effective_arrival = min(220.0, max(arrival_meters, speed_ms * 10.0))
    speed_kmh = round(speed_ms * 3.6, 1)

    # Fase 1: Caminhada até o ponto de embarque (alerta de chegada ao ponto + detecção de embarque)
    if active_state is not None and active_state.get("trip_phase") == "boarding":
        b_lat = active_state.get("boarding_lat")
        b_lng = active_state.get("boarding_lng")
        if b_lat is not None and b_lng is not None:
            dist_boarding = haversine(payload.lat, payload.lng, float(b_lat), float(b_lng))
            b_name = active_state.get("boarding_stop_name") or "ponto de embarque"
            b_line = active_state.get("current_line") or ""
            b_alerted = bool(active_state.get("boarding_arrived_alerted"))

            if dist_boarding <= 35.0 and not b_alerted:
                linha_txt = f" da linha {b_line}" if b_line else ""
                b_msg = (
                    f"Você chegou no ponto de embarque{linha_txt} ({b_name}), "
                    f"a cerca de {int(dist_boarding)} metros. Aguarde o ônibus aqui."
                )
                from modules import inject_mock_gps
                enviado = await inject_mock_gps(payload.sessionID, b_msg)
                if enviado:
                    active_state["boarding_arrived_alerted"] = True
                    await asyncio.to_thread(save_session_state_only, payload.userID, payload.sessionID, active_state)
                    record_app_log("INFO", "gps-boarding", f"{payload.sessionID}: chegou no embarque ({b_name}, {int(dist_boarding)}m)")
                    return {
                        "status": "boarding_arrived",
                        "phase": "boarding",
                        "distance_boarding": dist_boarding,
                        "boarding_stop_name": b_name,
                    }

            # Detecta embarque no ônibus: já chegou ao ponto e se afastou > 80m, OU está em velocidade de ônibus (>= 16 km/h) afastando-se do embarque
            if (b_alerted and dist_boarding > 80.0) or (speed_ms >= 4.5 and dist_boarding > 60.0):
                active_state["trip_phase"] = "in_transit"
                active_state["boarded_at_ts"] = time.time()
                active_state["boarded_dist_to_target"] = distancia
                active_state["last_dist_to_target"] = distancia
                active_state["wrong_way_streak"] = 0
                await asyncio.to_thread(save_session_state_only, payload.userID, payload.sessionID, active_state)
                record_app_log("INFO", "gps-boarding", f"{payload.sessionID}: embarque detectado (vel={speed_kmh} km/h, dist_emb={int(dist_boarding)}m)")

    # Registra distância inicial em trânsito e rastreia afastamento contínuo (ônibus no sentido contrário)
    wrong_way_triggered = False
    if active_state is not None and active_state.get("trip_phase") == "in_transit":
        if active_state.get("boarded_dist_to_target") is None:
            active_state["boarded_dist_to_target"] = distancia
        last_d = active_state.get("last_dist_to_target")
        if last_d is not None and distancia > float(last_d) + 25.0:
            active_state["wrong_way_streak"] = int(active_state.get("wrong_way_streak", 0)) + 1
        elif last_d is not None and distancia < float(last_d) - 10.0:
            active_state["wrong_way_streak"] = 0
        active_state["last_dist_to_target"] = distancia
        if (
            int(active_state.get("alert_stage", 0)) == 0
            and not bool(active_state.get("wrong_way_alerted"))
            and int(active_state.get("wrong_way_streak", 0)) >= 2
            and distancia > float(active_state["boarded_dist_to_target"]) + 350.0
        ):
            wrong_way_triggered = True

    # Atualiza menor distância já observada para detectar "passou do ponto"
    prev_min = active_state.get("min_distance_seen") if active_state is not None else None
    min_dist = distancia if prev_min is None else min(float(prev_min), distancia)
    if active_state is not None:
        active_state["min_distance_seen"] = min_dist

    transit_legs = (active_state.get("transit_legs") or []) if active_state is not None else []
    leg_index = int(active_state.get("current_leg_index", 0)) if active_state is not None else 0
    has_next_leg = bool(transit_legs and (leg_index + 1) < len(transit_legs))

    # Controle de estágios para avisar apenas 1 vez em cada faixa (sem spam a cada 5s)
    # 0 = longe | 1 = aviso de aproximação enviado | 2 = aviso de descida imediata enviado
    current_stage = int(active_state.get("alert_stage", 0)) if active_state is not None else 0

    # Se já concluiu a perna atual de baldeação e se afastou > 120m do ponto, avança automaticamente para o próximo ônibus
    if active_state is not None and current_stage == 2 and has_next_leg and distancia > 120:
        from acessibus.agent import _apply_leg_to_state
        next_leg = transit_legs[leg_index + 1]
        _apply_leg_to_state(active_state, next_leg, leg_index + 1)
        log_msg = (
            f"Baldeação avançada automaticamente para etapa {leg_index + 2}/{len(transit_legs)}: "
            f"linha {next_leg.get('linha', '')} -> {next_leg.get('target_stop_name')}"
        )
        print(log_msg, flush=True)
        record_app_log("INFO", "gps-transfer", f"{payload.sessionID}: {log_msg}")
        return {
            "status": "next_leg_started",
            "leg_index": leg_index + 1,
            "total_legs": len(transit_legs),
            "target_stop_name": next_leg.get("target_stop_name"),
            "target_lat": next_leg.get("target_lat"),
            "target_lng": next_leg.get("target_lng"),
        }

    msg = None
    next_stage = current_stage
    event_kind = "ok"

    # Detecção de "passou do ponto": já entrou na zona de aproximação e agora está se afastando > 120m do mínimo
    overshoot_alerted = bool(active_state.get("overshoot_alerted")) if active_state is not None else False
    if wrong_way_triggered:
        cur_line = (active_state.get("current_line") or "") if active_state is not None else ""
        linha_txt = f" da linha {cur_line}" if cur_line else ""
        msg = (
            f"Atenção! Parece que o ônibus está se afastando do seu ponto de descida ({target_stop_name}), "
            f"agora a cerca de {int(distancia)} metros. "
            f"Confirme se você está no sentido certo{linha_txt} ou quer que eu recalcule a rota?"
        )
        event_kind = "wrong_way_alert"
    elif (
        current_stage >= 1
        and not overshoot_alerted
        and not (current_stage == 2 and has_next_leg)
        and distancia > (min_dist + 120)
        and distancia > (effective_arrival + 120)
    ):
        msg = (
            f"Atenção! Parece que o ônibus passou do seu ponto de descida ({target_stop_name}), "
            f"pois você já está se afastando cerca de {int(distancia)} metros. "
            "Quer que eu veja o próximo ponto para descer e recalcular o trajeto?"
        )
        event_kind = "overshoot_alert"
    elif distancia < effective_arrival and current_stage < 2:
        if has_next_leg:
            next_line = transit_legs[leg_index + 1].get("linha") or "próximo ônibus"
            msg = (
                f"Atenção! Você está chegando agora no ponto de baldeação ({target_stop_name}), "
                f"a cerca de {int(distancia)} metros. Puxe o sinal para descer e pegar a linha {next_line}."
            )
        else:
            msg = f"Atenção! Você está chegando agora no ponto de descida ({target_stop_name}), a cerca de {int(distancia)} metros. Já pode puxar o sinal para descer."
        next_stage = 2
        event_kind = "alert_sent"
    elif distancia < effective_proximity and current_stage < 1:
        tipo_ponto = "ponto de baldeação" if has_next_leg else "ponto de descida"
        msg = f"Prepare-se! Você está se aproximando do {tipo_ponto} ({target_stop_name}), a aproximadamente {int(distancia)} metros. Eu te aviso na hora exata de descer."
        next_stage = 1
        event_kind = "alert_sent"

    if msg:
        from modules import inject_mock_gps
        enviado = await inject_mock_gps(payload.sessionID, msg)
        if enviado:
            if active_state is not None:
                if event_kind == "overshoot_alert":
                    active_state["overshoot_alerted"] = True
                elif event_kind == "wrong_way_alert":
                    active_state["wrong_way_alerted"] = True
                else:
                    active_state["alert_stage"] = next_stage
                    # Ao chegar no ponto de descida (estágio 2), registra telemetria anonimizada do tempo real da viagem
                    if next_stage == 2 and active_state.get("boarded_at_ts") and not active_state.get("telemetry_recorded"):
                        try:
                            from modules.urbes import _get_current_day_key
                            now_dt = now_br()
                            day_type, _ = _get_current_day_key(now_dt)
                            actual_sec = int(time.time() - float(active_state["boarded_at_ts"]))
                            b_lat = active_state.get("boarding_lat")
                            b_lng = active_state.get("boarding_lng")
                            seg_dist = int(haversine(float(b_lat), float(b_lng), float(target_lat), float(target_lng))) if b_lat is not None and b_lng is not None else None
                            recorded = await asyncio.to_thread(
                                record_transit_observation,
                                line_code=str(active_state.get("current_line") or ""),
                                boarding_stop=str(active_state.get("boarding_stop_name") or ""),
                                arrival_stop=str(target_stop_name or ""),
                                day_type=day_type,
                                hour_bucket=now_dt.hour,
                                actual_sec=actual_sec,
                                predicted_sec=active_state.get("predicted_leg_sec"),
                                distance_m=seg_dist,
                            )
                            if recorded:
                                active_state["telemetry_recorded"] = True
                        except Exception as tel_err:
                            print(f"[Telemetria] aviso ao registrar observação: {tel_err}", flush=True)
                await asyncio.to_thread(save_session_state_only, payload.userID, payload.sessionID, active_state)
            alert_summary = (
                f"Alerta GPS ({event_kind}, estágio {next_stage}) para {payload.sessionID}: "
                f"{int(distancia)}m até {target_stop_name} (vel={speed_kmh} km/h, raios={int(effective_proximity)}m/{int(effective_arrival)}m)"
            )
            print(alert_summary, flush=True)
            record_app_log("WARN" if event_kind == "overshoot_alert" else "INFO", "gps-alert", alert_summary)
            return {
                "status": event_kind,
                "stage": next_stage,
                "distance": distancia,
                "speed_kmh": speed_kmh,
                "effective_proximity_m": int(effective_proximity),
                "effective_arrival_m": int(effective_arrival),
                "target_stop_name": target_stop_name,
                "target_lat": target_lat,
                "target_lng": target_lng,
            }

    return {
        "status": "ok",
        "stage": current_stage,
        "distance": distancia,
        "speed_kmh": speed_kmh,
        "effective_proximity_m": int(effective_proximity),
        "effective_arrival_m": int(effective_arrival),
        "target_stop_name": target_stop_name,
        "target_lat": target_lat,
        "target_lng": target_lng,
    }

# Rota WebSocket nativa dedicada exclusivamente a manter um canal contínuo de áudio (Live Stream)
@app.websocket("/ws/chat/{userID}/{sessionID}")
async def websocket_chat(
    websocket: WebSocket,
    userID: str,
    sessionID: str,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    accuracy: Optional[float] = None,
    token: Optional[str] = None,
):
    if is_auth_required():
        claims = verify_auth_token(token or get_login_session_token(websocket.cookies.get(LOGIN_COOKIE, "")))
        if not claims or claims.get("sub") != userID:
            await websocket.close(code=4401)
            return
    await process_audio_stream(websocket, userID, sessionID, lat=lat, lng=lng, accuracy=accuracy)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0")
