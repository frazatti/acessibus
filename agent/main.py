from fastapi import FastAPI, WebSocket, Request, Response, HTTPException
from fastapi.responses import FileResponse, RedirectResponse
import uvicorn
import asyncio
from modules import process_text_message, process_audio_stream, inject_mock_gps
from modules.admin import (
    require_admin,
    record_audit,
    list_audit,
    get_managed_env_view,
    save_runtime_env,
    is_maintenance_mode,
    get_alert_distances,
    list_users,
    add_user,
    delete_user,
)
from models import ChatRequest
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, Union
import hashlib
import secrets
import json
import os
import math
import logging
import time

START_TIME = time.time()

# ============================================================================
# Monkey Patch da biblioteca google-adk
# ============================================================================
# Isso garante que a injeção de Mock GPS (textos curtos) funcione sem precisarmos
# alterar a biblioteca instalada no site-packages.
try:
    print("Tentando aplicar monkey patch em GeminiLlmConnection...", flush=True)
    from google.adk.models.gemini_llm_connection import GeminiLlmConnection
    from google.genai import types
    
    _original_send_content = GeminiLlmConnection.send_content

    async def _patched_send_content(self, content: types.Content):
        assert content.parts
        if not content.parts[0].function_response:
            # Desvio estratégico para Mock GPS e textos curtos em Live stream
            if len(content.parts) == 1 and content.parts[0].text:
                print("MonkeyPatch: Enviando texto curto via send_realtime_input", flush=True)
                await self._gemini_session.send_realtime_input(text=content.parts[0].text)
                return
        
        # Fluxo normal para outras situações
        await _original_send_content(self, content)

    GeminiLlmConnection.send_content = _patched_send_content
    print("Monkey patch aplicado com sucesso em GeminiLlmConnection.send_content", flush=True)

    _original_send_realtime = GeminiLlmConnection.send_realtime

    async def _patched_send_realtime(self, input):
        if isinstance(input, types.Blob):
            mime = getattr(input, "mime_type", "") or ""
            if mime.startswith("audio/"):
                print("MonkeyPatch: Enviando audio via parameter 'audio'", flush=True)
                await self._gemini_session.send_realtime_input(audio=input)
                return
            elif mime.startswith("video/"):
                print("MonkeyPatch: Enviando video via parameter 'video'", flush=True)
                await self._gemini_session.send_realtime_input(video=input)
                return
        await _original_send_realtime(self, input)

    GeminiLlmConnection.send_realtime = _patched_send_realtime
    print("Monkey patch aplicado com sucesso em GeminiLlmConnection.send_realtime", flush=True)
except Exception as e:
    print(f"ERRO CRÍTICO AO APLICAR MONKEY PATCH: {e}", flush=True)
    raise e
# ============================================================================

# Define que o limitador de requisições rastreará o IP dos usuários
limiter = Limiter(key_func=get_remote_address)
app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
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
# Painel Administrativo (UI estática em /admin e API protegida em /admin/*)
# ============================================================================
ADMIN_UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "admin")


@app.get("/admin")
async def admin_redirect():
    return RedirectResponse(url="/admin/")


@app.get("/admin/")
async def admin_index():
    return FileResponse(os.path.join(ADMIN_UI_DIR, "index.html"), media_type="text/html")


@app.get("/admin/admin.css")
async def admin_css():
    return FileResponse(os.path.join(ADMIN_UI_DIR, "admin.css"), media_type="text/css")


@app.get("/admin/admin.js")
async def admin_js():
    return FileResponse(os.path.join(ADMIN_UI_DIR, "admin.js"), media_type="application/javascript")


@app.get("/admin/overview")
async def admin_overview(request: Request):
    require_admin(request)
    from modules.runner import active_audio_sessions, active_sessions
    sessions_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sessions")
    persisted = 0
    if os.path.isdir(sessions_dir):
        persisted = sum(1 for f in os.listdir(sessions_dir) if f.endswith(".json") and f != "runtime_env.json")

    return {
        "ok": True,
        "uptime_sec": int(time.time() - START_TIME),
        "maintenance": is_maintenance_mode(),
        "active_audio_sessions": len(active_audio_sessions),
        "active_sessions": len(active_sessions),
        "persisted_sessions": persisted,
        "users_count": len(list_users()),
        "text_model": os.getenv("TEXT_MODEL", "gemini-2.5-flash"),
        "audio_model": os.getenv("AUDIO_MODEL", "gemini-3.1-flash-live-preview"),
    }


@app.get("/admin/env")
async def admin_get_env(request: Request):
    require_admin(request)
    return {"items": get_managed_env_view()}


class EnvUpdateRequest(BaseModel):
    updates: dict[str, str]


@app.post("/admin/env")
async def admin_update_env(request: Request, payload: EnvUpdateRequest):
    ip = require_admin(request)
    changed = save_runtime_env(payload.updates)
    from acessibus.agent import reload_agent_config
    reloaded = reload_agent_config()
    record_audit("update-env", ", ".join(f"{k}={v}" for k, v in changed.items()) or "sem alterações", ip)
    return {"ok": True, "changed": changed, "reloaded": reloaded, "items": get_managed_env_view()}


@app.get("/admin/sessions")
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


@app.post("/admin/sessions/{session_id}/inject")
async def admin_inject_session(request: Request, session_id: str, payload: AdminInjectRequest):
    ip = require_admin(request)
    ok = await inject_mock_gps(session_id, payload.message)
    if not ok:
        raise HTTPException(status_code=404, detail="Sessão de áudio não encontrada ou inativa.")
    record_audit("inject-gps", f"{session_id}: {payload.message[:60]}", ip)
    return {"ok": True}


@app.get("/admin/users")
async def admin_get_users(request: Request):
    require_admin(request)
    return {"users": list_users()}


class CreateUserRequest(BaseModel):
    username: str
    name: str
    password: str


@app.post("/admin/users")
async def admin_create_user(request: Request, payload: CreateUserRequest):
    ip = require_admin(request)
    add_user(payload.username, payload.name, payload.password)
    record_audit("create-user", payload.username, ip)
    return {"ok": True, "users": list_users()}


@app.delete("/admin/users/{username}")
async def admin_delete_user(request: Request, username: str):
    ip = require_admin(request)
    removed = delete_user(username)
    if not removed:
        raise HTTPException(status_code=404, detail="Usuário não encontrado.")
    record_audit("delete-user", username, ip)
    return {"ok": True, "users": list_users()}


class MaintenanceRequest(BaseModel):
    enabled: bool


@app.post("/admin/maintenance")
async def admin_maintenance(request: Request, payload: MaintenanceRequest):
    ip = require_admin(request)
    save_runtime_env({"MAINTENANCE_MODE": "true" if payload.enabled else "false"})
    record_audit("maintenance", "on" if payload.enabled else "off", ip)
    return {"ok": True, "maintenance": is_maintenance_mode()}


@app.post("/admin/restart")
async def admin_restart(request: Request):
    ip = require_admin(request)
    record_audit("restart", "Reinício solicitado via painel admin", ip)
    loop = asyncio.get_running_loop()
    loop.call_later(0.3, os._exit, 0)
    return {"ok": True, "restarting": True}


@app.get("/admin/audit")
async def admin_audit(request: Request):
    require_admin(request)
    return {"events": list_audit()}


@app.post("/chat")
# Aplica limite de requisições por IP (ex: 5 requisições por minuto) para evitar abusos
@limiter.limit("5/minute") 
async def chat(request: Request, payload: ChatRequest):
    if is_maintenance_mode():
        raise HTTPException(status_code=503, detail="AcessiBus em manutenção no momento. Tente novamente em instantes.")
    # Redireciona o payload para o processador responsável apenas pelas respostas textuais
    resposta = await process_text_message(payload)
    return {"response": resposta}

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

LOGIN_COOKIE = "acessibus_session"
LOGIN_TTL = 12 * 60 * 60
login_sessions: dict[str, tuple[float, dict[str, str]]] = {}


@app.post("/login")
async def login(payload: LoginRequest, request: Request, response: Response):
    # Simula autenticação segura
    users_path = os.path.join(os.path.dirname(__file__), "users.json")
    
    if not os.path.exists(users_path):
        raise HTTPException(status_code=500, detail="Base de usuários não encontrada.")
    
    with open(users_path, "r") as f:
        data = json.load(f)
        users = data.get("users", [])
    
    # Gera hash da senha enviada
    password_hash = hashlib.sha256(payload.password.encode()).hexdigest()
    
    user = next((u for u in users if u["username"] == payload.username and u["password_hash"] == password_hash), None)
    
    if user:
        now = time.monotonic()
        for token, (expires, _) in list(login_sessions.items()):
            if expires <= now:
                del login_sessions[token]
        login_sessions.pop(request.cookies.get(LOGIN_COOKIE, ""), None)

        account = {"name": user["name"], "username": user["username"]}
        token = secrets.token_urlsafe(32)
        login_sessions[token] = (now + LOGIN_TTL, account)
        response.set_cookie(
            LOGIN_COOKIE, token, httponly=True, samesite="lax",
            secure=request.url.scheme == "https",
        )
        response.headers["Cache-Control"] = "no-store"
        return {
            "status": "success",
            "user": account,
        }
    else:
        raise HTTPException(status_code=401, detail="Credenciais inválidas.")


@app.get("/session")
async def get_login_session(request: Request, response: Response):
    token = request.cookies.get(LOGIN_COOKIE, "")
    session = login_sessions.get(token)
    if session is None or session[0] <= time.monotonic():
        login_sessions.pop(token, None)
        raise HTTPException(status_code=401, detail="Sessão expirada.")
    response.headers["Cache-Control"] = "no-store"
    return {"user": session[1]}


@app.post("/logout", status_code=204)
async def logout(request: Request, response: Response):
    login_sessions.pop(request.cookies.get(LOGIN_COOKIE, ""), None)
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
    lat: float
    lng: float
    heading: Optional[float] = None
    targetLat: float
    targetLng: float

@app.post("/update-position")
async def update_position(payload: PositionRequest):
    if payload.lat == 0 and payload.lng == 0:
        return {"status": "ignored", "detail": "Coordenadas GPS ainda não disponíveis."}

    # Tenta obter as coordenadas finais reais do destino da sessão ativa
    target_lat = payload.targetLat
    target_lng = payload.targetLng
    
    loaded_from_memory = False
    
    # 1. Tenta buscar em memória na sessão de áudio ativa (tempo real durante a chamada)
    try:
        from modules.runner import active_sessions
        active_session = active_sessions.get(payload.sessionID)
        if active_session and active_session.state is not None:
            state = active_session.state
            state["user_lat"] = payload.lat
            state["user_lng"] = payload.lng
            if "target_lat" in state and "target_lng" in state:
                target_lat = state["target_lat"]
                target_lng = state["target_lng"]
                loaded_from_memory = True
                print(f"UpdatePosition: Usando coordenadas do destino em memória ativa (Live): ({target_lat}, {target_lng})", flush=True)
    except Exception as e:
        print(f"Erro ao buscar destino em memória ativa: {e}", flush=True)

    # 2. Se não estiver na memória, busca no histórico persistido em disco
    if not loaded_from_memory:
        try:
            from modules.persistence import load_session_history
            saved_data = load_session_history("admin", payload.sessionID)
            if isinstance(saved_data, dict) and "state" in saved_data:
                state = saved_data["state"]
                if "target_lat" in state and "target_lng" in state:
                    target_lat = state["target_lat"]
                    target_lng = state["target_lng"]
                    print(f"UpdatePosition: Usando coordenadas do destino em disco: ({target_lat}, {target_lng})", flush=True)
        except Exception as e:
            print(f"Erro ao buscar destino persistido em disco: {e}", flush=True)

    distancia = haversine(payload.lat, payload.lng, target_lat, target_lng)
    proximity_meters, arrival_meters = get_alert_distances()

    # Se estiver abaixo da distância configurada, avisa o agente
    if distancia < proximity_meters:
        msg = f"Estamos chegando perto! Você está a aproximadamente {int(distancia)} metros do destino."
        # Se estiver MUITO perto, muda a mensagem
        if distancia < arrival_meters:
            msg = "Atenção! Você está chegando exatamente agora no ponto de descida."
            
        from modules import inject_mock_gps
        await inject_mock_gps(payload.sessionID, msg)
        return {"status": "alert_sent", "distance": distancia, "target_lat": target_lat, "target_lng": target_lng}
    
    return {"status": "ok", "distance": distancia, "target_lat": target_lat, "target_lng": target_lng}

# Rota WebSocket nativa dedicada exclusivamente a manter um canal contínuo de áudio (Live Stream)
@app.websocket("/ws/chat/{userID}/{sessionID}")
async def websocket_chat(
    websocket: WebSocket,
    userID: str,
    sessionID: str,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
):
    await process_audio_stream(websocket, userID, sessionID, lat=lat, lng=lng)

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0")
