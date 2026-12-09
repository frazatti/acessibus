import os
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except ImportError:
    ZoneInfo = None  # type: ignore[assignment]

DEFAULT_TZ_NAME = os.getenv("APP_TIMEZONE", "America/Sao_Paulo").strip() or "America/Sao_Paulo"


def get_app_tz():
    """Retorna o fuso America/Sao_Paulo (com fallback fixo UTC-3 caso tzdata não exista na imagem slim)."""
    if ZoneInfo is not None:
        try:
            return ZoneInfo(DEFAULT_TZ_NAME)
        except Exception:
            pass
    return timezone(timedelta(hours=-3), name="BRT")


APP_TZ = get_app_tz()


def now_br() -> datetime:
    """Data/hora atual no fuso horário de Brasília/Sorocaba (America/Sao_Paulo)."""
    return datetime.now(APP_TZ)


def fromtimestamp_br(ts: float) -> datetime:
    """Converte timestamp epoch para data/hora local (America/Sao_Paulo)."""
    return datetime.fromtimestamp(float(ts), tz=APP_TZ)
