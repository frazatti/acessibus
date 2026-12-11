from google.adk.runners import Runner
from google.adk.agents.run_config import RunConfig
from google.adk.sessions import InMemorySessionService
from google.adk.events import Event 
from pydantic import BaseModel
from acessibus import acessiBusTextAgent, acessiBusAudioAgent
from models import ChatRequest
from google.genai.types import Content, Part
from google.genai import types
from .persistence import save_interaction, load_session_history
from typing import Optional
from fastapi import WebSocket, WebSocketDisconnect
from google.adk.agents.live_request_queue import LiveRequestQueue
import asyncio
import json
import math
import os
import time

active_audio_sessions = {}
active_sessions = {}


APP_NAME = "acessibus"


def _dist_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _bearing_deg(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lng2 - lng1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def record_user_telemetry(
    state: dict,
    lat: float,
    lng: float,
    heading: Optional[float] = None,
    gps_heading: Optional[float] = None,
    accuracy: Optional[float] = None,
) -> None:
    """Atualiza posição, precisão, bússola e trajetória recente (movement_bearing) no state da sessão."""
    if state is None:
        return
    now = time.time()
    state["user_lat"] = float(lat)
    state["user_lng"] = float(lng)

    if accuracy is not None:
        try:
            acc = float(accuracy)
            if not math.isnan(acc) and acc >= 0:
                state["user_accuracy"] = acc
        except (TypeError, ValueError):
            pass

    if heading is not None:
        try:
            state["user_heading"] = float(heading) % 360.0
            state["user_heading_ts"] = now
        except (TypeError, ValueError):
            pass

    if gps_heading is not None:
        try:
            gh = float(gps_heading)
            if not math.isnan(gh):
                state["movement_bearing"] = gh % 360.0
                state["movement_ts"] = now
        except (TypeError, ValueError):
            pass

    trail = state.get("gps_trail")
    if not isinstance(trail, list):
        trail = []

    if not trail:
        trail.append({"lat": float(lat), "lng": float(lng), "ts": now})
    else:
        last = trail[-1]
        moved = _dist_m(last["lat"], last["lng"], float(lat), float(lng))
        # Registra novo ponto na trajetória quando o usuário se desloca >= 8 metros
        if moved >= 8.0:
            state["movement_bearing"] = _bearing_deg(last["lat"], last["lng"], float(lat), float(lng))
            state["movement_ts"] = now
            dt = now - float(last.get("ts", now))
            if 1.0 <= dt <= 60.0:
                inst_speed = moved / dt
                # Filtra saltos irreais de GPS (> 126 km/h)
                if inst_speed <= 35.0:
                    prev_speed = state.get("speed_ms")
                    state["speed_ms"] = round(
                        (0.5 * float(prev_speed) + 0.5 * inst_speed) if prev_speed is not None else inst_speed,
                        2,
                    )
                    state["speed_ts"] = now
            trail.append({"lat": float(lat), "lng": float(lng), "ts": now})
            if len(trail) > 6:
                trail = trail[-6:]

    state["gps_trail"] = trail

async def _record_usage_async(
    user_id: str,
    session_id: Optional[str],
    channel: str,
    model: str,
    usage_meta,
) -> None:
    if not usage_meta:
        return
    try:
        inp = int(getattr(usage_meta, "prompt_token_count", 0) or 0)
        out = int(getattr(usage_meta, "candidates_token_count", 0) or 0)
        tot = int(getattr(usage_meta, "total_token_count", 0) or (inp + out))
        if tot <= 0:
            return
        from modules.db import record_token_usage_db
        from modules.observability import log_token_usage_event
        await asyncio.to_thread(
            record_token_usage_db,
            user_id=user_id,
            model=str(model or "unknown"),
            channel=channel,
            input_tokens=inp,
            output_tokens=out,
            total_tokens=tot,
            session_id=session_id,
        )
        log_token_usage_event(user_id, session_id, channel, str(model or "unknown"), inp, out, tot)
    except Exception as e:
        print(f"[Tokens] Aviso ao registrar uso de tokens: {e}", flush=True)


async def _compact_overflow_history(
    prev_summary: str,
    overflow_turns: list,
    user_id: str = "admin",
    session_id: Optional[str] = None,
) -> str:
    """Compacta turnos antigos que saíram da janela deslizante em um resumo enxuto (economiza tokens)."""
    try:
        from google import genai
        client = genai.Client()
        model = os.getenv("TEXT_MODEL", "gemini-2.5-flash")

        lines = []
        for t in overflow_turns:
            u = str(t.get("user", "")).strip()
            a = str(t.get("agent", "")).strip()
            if u or a:
                lines.append(f"Usuário: {u}\nAcessiBus: {a[:300]}")

        prompt = (
            "Resuma em no máximo 5 tópicos curtos os fatos importantes da conversa abaixo "
            "(endereços frequentes citados, destinos, linhas de ônibus já consultadas e preferências do passageiro). "
            "Ignore saudações e textos genéricos. Seja extremamente conciso.\n\n"
        )
        if prev_summary:
            prompt += f"Resumo anterior:\n{prev_summary}\n\n"
        prompt += "Novas mensagens antigas para incorporar:\n" + "\n---\n".join(lines)

        resp = await asyncio.to_thread(
            client.models.generate_content,
            model=model,
            contents=prompt,
        )
        await _record_usage_async(user_id, session_id, "compaction", model, getattr(resp, "usage_metadata", None))
        text = (getattr(resp, "text", None) or "").strip()
        if text:
            return text[:1200]
    except Exception as e:
        print(f"[Compaction] Aviso ao compactar histórico: {e}", flush=True)

    # Fallback determinístico sem custo de API se a chamada falhar
    fallback_bits = [prev_summary] if prev_summary else []
    for t in overflow_turns[-4:]:
        u = str(t.get("user", "")).strip()
        if u:
            fallback_bits.append(f"- Usuário perguntou: {u[:120]}")
    return "\n".join(fallback_bits)[:1200]


async def process_text_message(data: ChatRequest, isAudio: Optional[bool] = False):
    # Instância local para garantir isolamento entre requests
    local_service = InMemorySessionService()
    
    # Tenta restaurar dados anteriores salvos (em JSON ou Firebase, dependendo da persistência)
    saved_data = load_session_history(data.userID, data.sessionID)
    
    # Extrai o cognitivo do agente (é como se fosse a "memória de trabalho" da conversa)
    initial_state = saved_data.get("state", {}) if isinstance(saved_data, dict) else {}
    initial_state["_user_id"] = data.userID
    initial_state["_session_id"] = data.sessionID
    from modules.db import get_user_preferences_db
    initial_state["user_preferences"] = await asyncio.to_thread(get_user_preferences_db, data.userID)

    # Atualiza a localização real do usuário no estado da sessão, se enviada pelo frontend
    if data.lat is not None and data.lng is not None and not (data.lat == 0 and data.lng == 0):
        initial_state["user_lat"] = data.lat
        initial_state["user_lng"] = data.lng
        if data.accuracy is not None:
            initial_state["user_accuracy"] = float(data.accuracy)

    # Obter histórico de mensagens com janela deslizante + compactação do excedente
    messages = saved_data.get("messages", []) if isinstance(saved_data, dict) else saved_data
    try:
        max_turns = max(2, int(os.getenv("MAX_CHAT_HISTORY_TURNS", "16")))
    except ValueError:
        max_turns = 16

    if isinstance(messages, list) and len(messages) > max_turns:
        overflow_count = len(messages) - max_turns
        summarized_count = int(initial_state.get("summarized_count", 0))
        # Só compacta em lotes de >= 4 turnos antigos para evitar chamadas extras a cada mensagem
        if overflow_count - summarized_count >= 4 or (summarized_count == 0 and overflow_count > 0):
            new_overflow = messages[summarized_count:overflow_count]
            prev_summary = str(initial_state.get("conversation_summary", "") or "")
            initial_state["conversation_summary"] = await _compact_overflow_history(
                prev_summary, new_overflow, user_id=data.userID, session_id=data.sessionID
            )
            initial_state["summarized_count"] = overflow_count
        recent_messages = messages[-max_turns:]
    else:
        recent_messages = messages if isinstance(messages, list) else []

    # 2. Cria a sessão com o estado inicial (já incluindo eventual resumo compactado)
    session = await local_service.create_session(
        app_name=APP_NAME,
        user_id=data.userID,
        session_id=data.sessionID,
        state=initial_state
    )

    # Injeta o resumo compactado do histórico antigo antes da janela recente
    summary_text = str(initial_state.get("conversation_summary", "") or "").strip()
    if summary_text:
        await local_service.append_event(
            session=session,
            event=Event(
                author="user",
                content=Content(role="user", parts=[Part(text=f"[Resumo do contexto anterior da conversa]\n{summary_text}")])
            )
        )
        await local_service.append_event(
            session=session,
            event=Event(
                author=APP_NAME,
                content=Content(role="model", parts=[Part(text="Entendido, vou manter esse contexto em mente.")])
            )
        )

    for msg in recent_messages:
        # Evento do Usuário
        await local_service.append_event(
            session=session,
            event=Event(
                author="user", 
                content=Content(role="user", parts=[Part(text=msg["user"])])
            )
        )
        # Registramos a fala do Assistente para manter o fio da meada (O autor deve corresponder ao APP_NAME)
        await local_service.append_event(
            session=session,
            event=Event(
                author=APP_NAME, 
                content=Content(role="model", parts=[Part(text=msg["agent"])])
            )
        )

    # Injeta a dependência do agente no motor local de processamento (Runner)
    runner = Runner(
        agent=acessiBusTextAgent, 
        session_service=local_service,
        app_name=APP_NAME
    )
    
    # 4. Executa e coleta a resposta
    full_response = ""
    new_message_content = Content(role="user", parts=[Part(text=data.message)]) 

    # O Runner vai processar a new_message considerando o history que injetamos acima
    text_model_name = str(getattr(acessiBusTextAgent, "model", None) or os.getenv("TEXT_MODEL", "gemini-2.5-flash"))
    async for event in runner.run_async(
        user_id=data.userID,
        session_id=data.sessionID,
        new_message=new_message_content
    ):
        usage_meta = getattr(event, "usage_metadata", None)
        if usage_meta:
            await _record_usage_async(data.userID, data.sessionID, "text", text_model_name, usage_meta)
        # Extrai o texto dos chunks da resposta
        if event.content and event.content.parts:
            for part in event.content.parts:
                if part.text:
                    full_response += part.text

    # 3. Processamento Finalizado: Salvamos o novo estado consolidado
    final_state = session.state 
    save_interaction(
        user_id=data.userID, 
        session_id=data.sessionID, 
        user_msg=data.message, 
        agent_msg=full_response, 
        current_state=final_state
    )

    return full_response

async def process_audio_stream(
    websocket: WebSocket,
    userID: str,
    sessionID: str,
    lat: Optional[float] = None,
    lng: Optional[float] = None,
    accuracy: Optional[float] = None,
):
    await websocket.accept()
    local_service = InMemorySessionService()
    
    saved_data = load_session_history(userID, sessionID)
    initial_state = saved_data.get("state", {}) if isinstance(saved_data, dict) else {}
    initial_state["_user_id"] = userID
    initial_state["_session_id"] = sessionID
    from modules.db import get_user_preferences_db
    initial_state["user_preferences"] = await asyncio.to_thread(get_user_preferences_db, userID)

    if lat is not None and lng is not None and not (lat == 0 and lng == 0):
        initial_state["user_lat"] = lat
        initial_state["user_lng"] = lng
        if accuracy is not None:
            initial_state["user_accuracy"] = float(accuracy)
        print(f"Sessão de áudio iniciada com GPS real: ({lat}, {lng})", flush=True)

    session = await local_service.create_session(
        app_name=APP_NAME,
        user_id=userID,
        session_id=sessionID,
        state=initial_state
    )
    active_sessions[sessionID] = session

    # Como estamos lidando com um fluxo contínuo de áudio (live stream), optamos por 
    # não carregar o histórico estático inteiro mensagem a mensagem. Deixamos a API do Gemini 
    # gerenciar o contexto em tempo real, enquanto o ADK organiza a persistência local.

    runner = Runner(
        agent=acessiBusAudioAgent,
        session_service=local_service,
        app_name=APP_NAME
    )
    
    queue = LiveRequestQueue()
    active_audio_sessions[sessionID] = queue

    # Estado da viagem ativa já fica restaurado em session.state (lido pelas tools sem disparar fala espontânea)
    if initial_state.get("target_lat") is not None and int(initial_state.get("alert_stage", 0)) < 2:
        print(
            f"[WS Reconexão] Estado de viagem restaurado para {sessionID}: "
            f"{initial_state.get('target_stop_name')} (fase={initial_state.get('trip_phase', 'in_transit')})",
            flush=True,
        )

    async def receive_from_ws():
        try:
            while True:
                msg = await websocket.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if "bytes" in msg and msg["bytes"]:
                    data = msg["bytes"]
                    blob = types.Blob(mime_type="audio/pcm;rate=16000", data=data) 
                    queue.send_realtime(blob)
                elif "text" in msg and msg["text"]:
                    text_cmd = msg["text"]
                    if text_cmd == "START":
                        print("Recebido sinal START: Iniciando atividade do usuário", flush=True)
                        queue.send_activity_start()
                    elif text_cmd == "END":
                        print("Recebido sinal END: Finalizando atividade do usuário", flush=True)
                        queue.send_activity_end()
                    elif text_cmd.startswith("{"):
                        try:
                            payload = json.loads(text_cmd)
                            if payload.get("type") == "LOCATION":
                                loc_lat = payload.get("lat")
                                loc_lng = payload.get("lng")
                                if loc_lat is not None and loc_lng is not None and not (loc_lat == 0 and loc_lng == 0):
                                    record_user_telemetry(
                                        session.state,
                                        float(loc_lat),
                                        float(loc_lng),
                                        heading=payload.get("heading"),
                                        gps_heading=payload.get("gpsHeading"),
                                        accuracy=payload.get("accuracy"),
                                    )
                                    print(f"GPS atualizado via WS: ({loc_lat}, {loc_lng})", flush=True)
                        except Exception as parse_err:
                            print(f"Erro ao processar mensagem JSON do WS: {parse_err}", flush=True)
        except WebSocketDisconnect:
            pass
        except Exception as e:
            print(f"Erro no receive WS: {e}", flush=True)
            from modules.admin import record_app_log
            record_app_log("ERROR", "ws-receive", f"Sessão {sessionID}: {e}")
        finally:
            queue.close()

    user_transcript_parts: list[str] = []
    agent_transcript_parts: list[str] = []
    audio_model_name = str(getattr(acessiBusAudioAgent, "model", None) or os.getenv("AUDIO_MODEL", "gemini-3.1-flash-live-preview"))

    async def flush_voice_turn() -> None:
        u_txt = " ".join(p.strip() for p in user_transcript_parts if p and p.strip()).strip()
        a_txt = " ".join(p.strip() for p in agent_transcript_parts if p and p.strip()).strip()
        user_transcript_parts.clear()
        agent_transcript_parts.clear()
        if not u_txt and not a_txt:
            return
        try:
            await asyncio.to_thread(
                save_interaction,
                userID,
                sessionID,
                u_txt or "[Áudio do usuário]",
                a_txt or "[Resposta em áudio]",
                dict(session.state),
            )
            from modules.observability import log_voice_transcript
            log_voice_transcript(userID, sessionID, u_txt, a_txt)
        except Exception as tr_err:
            print(f"[Transcrição] Aviso ao salvar turno de voz: {tr_err}", flush=True)

    async def send_to_ws():
        try:
            # Desliga o VAD automático do Gemini Live: o modelo só escuta entre START e END (elimina fala espontânea por eco/ruído)
            live_run_config = RunConfig(
                realtime_input_config=types.RealtimeInputConfig(
                    automatic_activity_detection=types.AutomaticActivityDetection(
                        disabled=True,
                    )
                )
            )
            # Iniciamos o loop do runner consumindo items da request queue
            async for event in runner.run_live(
                user_id=userID,
                session_id=sessionID,
                live_request_queue=queue,
                run_config=live_run_config,
            ):
                usage_meta = getattr(event, "usage_metadata", None)
                if usage_meta:
                    await _record_usage_async(userID, sessionID, "audio", audio_model_name, usage_meta)

                if getattr(event, "interrupted", False):
                    await websocket.send_text(json.dumps({"type": "INTERRUPTED"}))

                in_tr = getattr(event, "input_transcription", None)
                if in_tr and getattr(in_tr, "text", None):
                    txt = str(in_tr.text)
                    user_transcript_parts.append(txt)
                    try:
                        await websocket.send_text(json.dumps({
                            "type": "TRANSCRIPT",
                            "sender": "user",
                            "text": txt,
                            "finished": bool(getattr(in_tr, "finished", False)),
                        }, ensure_ascii=False))
                    except Exception:
                        pass

                out_tr = getattr(event, "output_transcription", None)
                if out_tr and getattr(out_tr, "text", None):
                    txt = str(out_tr.text)
                    agent_transcript_parts.append(txt)
                    try:
                        await websocket.send_text(json.dumps({
                            "type": "TRANSCRIPT",
                            "sender": "agent",
                            "text": txt,
                            "finished": bool(getattr(out_tr, "finished", False)),
                        }, ensure_ascii=False))
                    except Exception:
                        pass

                if hasattr(event, "content") and event.content and event.content.parts:
                    for part in event.content.parts:
                        # Para Audio puro, o agent responde com inline_data.data
                        if part.inline_data:
                            await websocket.send_bytes(part.inline_data.data)
                        elif part.text:
                            print(f"Recebendo resposta em TEXTO: {part.text}")

                if getattr(event, "turn_complete", False):
                    await flush_voice_turn()
        except Exception as e:
            if "1000" in str(e):
                print("Assistente encerrou a transmissão (Tudo OK).")
            else:
                print(f"Erro no envio WS: {e}")
                from modules.admin import record_app_log
                record_app_log("ERROR", "gemini-live", f"Sessão {sessionID}: {e}")

    # Executa ambas rotinas paralelamente (leitura / escrita)
    try:
        await asyncio.gather(receive_from_ws(), send_to_ws())
    finally:
        await flush_voice_turn()
        active_audio_sessions.pop(sessionID, None)
        active_sessions.pop(sessionID, None)
        # Persiste o estado consolidado no SQLite sem criar mensagens artificiais no histórico
        from modules.db import save_session_state_only
        await asyncio.to_thread(save_session_state_only, userID, sessionID, dict(session.state))

async def inject_mock_gps(sessionID: str, message: str):
    queue = active_audio_sessions.get(sessionID)
    if queue:
        # Envia a mensagem text stream direto pra queue conectada ao modelo de vóz do audio
        content = types.Content(role="user", parts=[types.Part(text=f"[ALERTA GPS MOCK] {message}")])
        queue.send_content(content)
        return True
    return False