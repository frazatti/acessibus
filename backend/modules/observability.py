import os
from typing import Any, Optional

_logfire_mod: Any = None
_logfire_enabled: bool = False


def is_logfire_enabled() -> bool:
    return _logfire_enabled


def setup_observability(app: Any = None) -> bool:
    """Ativa Pydantic Logfire (OpenTelemetry) quando LOGFIRE_TOKEN estiver configurado.
    Captura apenas spans do Google ADK (chamadas de modelo LLM + tool calls), transcrições de voz e uso de tokens,
    sem instrumentar rotas HTTP genéricas (/login, /session, /update-position) para economizar cota de spans.
    """
    global _logfire_mod, _logfire_enabled
    token = (os.getenv("LOGFIRE_TOKEN") or "").strip()
    if not token:
        _logfire_enabled = False
        return False

    try:
        import logfire  # type: ignore[import-not-found]
    except ImportError:
        print("[Observability] Pacote 'logfire' não instalado; telemetria OTel externa desativada.", flush=True)
        _logfire_enabled = False
        return False

    try:
        # Habilita captura de prompts, respostas e args/retornos de tools no Google ADK
        # (respeita override explícito via env caso o operador queira desligar com "false")
        os.environ.setdefault("OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT", "true")
        os.environ.setdefault("ADK_CAPTURE_MESSAGE_CONTENT_IN_SPANS", "true")

        def _only_ai_traces(info: Any) -> float:
            """Mantém apenas traces que realmente chamam modelos/tools ADK ou eventos de IA (descarta /health, /login, /session, /update-position)."""
            scope = getattr(getattr(info.span, "instrumentation_scope", None), "name", "") or ""
            if scope in ("gcp.vertex.agent", "logfire"):
                return 1.0
            return 0.0

        logfire.configure(
            token=token,
            service_name=os.getenv("LOGFIRE_SERVICE_NAME", "acessibus-backend"),
            environment=os.getenv("LOGFIRE_ENV", "production"),
            send_to_logfire=True,
            metrics=False,
            sampling=logfire.SamplingOptions(tail=_only_ai_traces),
        )

        _logfire_mod = logfire
        _logfire_enabled = True
        print("[Observability] Pydantic Logfire ativado (tail sampling: somente chamadas de IA/ADK e tokens).", flush=True)
        return True
    except Exception as e:
        print(f"[Observability] Erro ao inicializar Logfire: {e}", flush=True)
        _logfire_enabled = False
        return False


def log_voice_transcript(user_id: str, session_id: str, user_text: str, agent_text: str) -> None:
    if not _logfire_enabled or _logfire_mod is None:
        return
    try:
        _logfire_mod.info(
            "voice_turn",
            user_id=user_id,
            session_id=session_id,
            user_transcript=(user_text or "")[:1000],
            agent_transcript=(agent_text or "")[:1500],
        )
    except Exception:
        pass


def log_token_usage_event(
    user_id: str,
    session_id: Optional[str],
    channel: str,
    model: str,
    input_tokens: int,
    output_tokens: int,
    total_tokens: int,
) -> None:
    if not _logfire_enabled or _logfire_mod is None:
        return
    try:
        _logfire_mod.info(
            "llm_token_usage",
            user_id=user_id,
            session_id=session_id,
            channel=channel,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
        )
    except Exception:
        pass
