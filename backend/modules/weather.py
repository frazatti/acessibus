import time
from typing import Any, Dict, Optional, Tuple
import httpx

OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"
WEATHER_TTL_SEC = 20 * 60  # 20 minutos de cache por grade (~1,1 km)
MAX_CACHE_ENTRIES = 200

_weather_cache: Dict[str, Tuple[float, Dict[str, Any]]] = {}

WMO_DESCRIPTIONS_PT: Dict[int, str] = {
    0: "céu limpo",
    1: "predominantemente limpo",
    2: "parcialmente nublado",
    3: "nublado",
    45: "neblina",
    48: "nevoeiro intenso",
    51: "garoa leve",
    53: "garoa moderada",
    55: "garoa forte",
    56: "garoa gelada leve",
    57: "garoa gelada forte",
    61: "chuva fraca",
    63: "chuva moderada",
    65: "chuva forte",
    66: "chuva congelante leve",
    67: "chuva congelante forte",
    71: "neve fraca",
    73: "neve moderada",
    75: "neve forte",
    80: "pancadas de chuva fracas",
    81: "pancadas de chuva moderadas",
    82: "pancadas de chuva fortes",
    95: "tempestade com trovoadas",
    96: "tempestade com granizo leve",
    99: "tempestade com granizo forte",
}

RAIN_CODES = {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}
HEAVY_CODES = {65, 67, 82, 95, 96, 99}


def _describe_wmo(code: Optional[int]) -> str:
    if code is None:
        return "condição indisponível"
    return WMO_DESCRIPTIONS_PT.get(int(code), "tempo instável")


def _trim_cache() -> None:
    if len(_weather_cache) <= MAX_CACHE_ENTRIES:
        return
    oldest = sorted(_weather_cache.items(), key=lambda kv: kv[1][0])[: len(_weather_cache) // 2]
    for k, _ in oldest:
        _weather_cache.pop(k, None)


def clear_weather_cache() -> None:
    _weather_cache.clear()


async def get_weather_async(
    lat: float,
    lng: float,
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[Dict[str, Any]]:
    """Consulta clima atual e previsão das próximas 3 horas via Open-Meteo (grátis, sem API key, cache 20 min)."""
    key = f"{round(float(lat), 2)},{round(float(lng), 2)}"
    now = time.time()
    cached = _weather_cache.get(key)
    if cached and (now - cached[0]) < WEATHER_TTL_SEC:
        return {**cached[1], "fonte": "open-meteo (cache)"}

    params = {
        "latitude": round(float(lat), 4),
        "longitude": round(float(lng), 4),
        "current": "temperature_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m",
        "hourly": "precipitation_probability,precipitation,weather_code",
        "forecast_hours": 3,
        "timezone": "America/Sao_Paulo",
    }

    try:
        if client is not None:
            resp = await client.get(OPEN_METEO_URL, params=params, timeout=3.5)
        else:
            async with httpx.AsyncClient() as tmp:
                resp = await tmp.get(OPEN_METEO_URL, params=params, timeout=3.5)

        if resp.status_code != 200:
            return None

        data = resp.json()
        cur = data.get("current") or {}
        hourly = data.get("hourly") or {}

        temp_c = cur.get("temperature_2m")
        feels_c = cur.get("apparent_temperature")
        precip_now = float(cur.get("precipitation") or 0.0)
        wmo_now = cur.get("weather_code")
        wind_kmh = cur.get("wind_speed_10m")

        probs = [int(p) for p in (hourly.get("precipitation_probability") or [])[:3] if p is not None]
        hourly_codes = [int(c) for c in (hourly.get("weather_code") or [])[:3] if c is not None]
        max_prob_2h = max(probs[:2]) if probs else 0
        max_prob_3h = max(probs) if probs else 0

        is_raining_now = precip_now >= 0.2 or (wmo_now is not None and int(wmo_now) in RAIN_CODES)
        is_heavy = (wmo_now is not None and int(wmo_now) in HEAVY_CODES) or any(c in HEAVY_CODES for c in hourly_codes[:2])

        alerta: Optional[str] = None
        if is_heavy:
            alerta = "Atenção: há previsão de chuva forte ou tempestade na região agora. Se puder, leve capa de chuva e conte com possíveis atrasos no trânsito."
        elif is_raining_now:
            alerta = f"Há registro de {_describe_wmo(wmo_now)} na região agora. Leve capa de chuva ou guarda-chuva."
        elif max_prob_2h >= 60:
            alerta = f"Há chance alta de chuva nas próximas horas (cerca de {max_prob_2h}%). Vale levar capa de chuva ou guarda-chuva."

        parsed: Dict[str, Any] = {
            "fonte": "open-meteo",
            "temperatura_c": round(float(temp_c), 1) if temp_c is not None else None,
            "sensacao_c": round(float(feels_c), 1) if feels_c is not None else None,
            "vento_kmh": round(float(wind_kmh), 1) if wind_kmh is not None else None,
            "condicao": _describe_wmo(wmo_now),
            "precipitacao_mm_agora": round(precip_now, 2),
            "chuva_agora": is_raining_now,
            "prob_chuva_prox_2h_pct": max_prob_2h,
            "prob_chuva_prox_3h_pct": max_prob_3h,
            "alerta_chuva": alerta,
        }

        _trim_cache()
        _weather_cache[key] = (now, parsed)
        return parsed
    except Exception as e:
        print(f"[Weather] Aviso ao consultar Open-Meteo: {e}", flush=True)
        return None
