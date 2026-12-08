import json
import os
import re
import time
from typing import Any, Dict, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SESSIONS_DIR = os.path.join(BASE_DIR, "sessions")
PLACE_CACHE_PATH = os.path.join(SESSIONS_DIR, "maps_place_cache.json")

PLACE_ID_TTL_SEC = 7 * 24 * 3600    # 7 dias (Place IDs podem ser cacheados)
NEARBY_TTL_SEC = 24 * 3600          # 24 horas em memória (~11m grid)
REVERSE_GEO_TTL_SEC = 10 * 60       # 10 minutos em memória (~11m grid)
MAX_MEM_ENTRIES = 500

_place_cache: Optional[Dict[str, Dict[str, Any]]] = None
_nearby_cache: Dict[str, Tuple[float, Optional[str]]] = {}
_revgeo_cache: Dict[str, Tuple[float, str]] = {}

_stats = {
    "place_id_hits": 0,
    "place_id_misses": 0,
    "nearby_hits": 0,
    "nearby_misses": 0,
    "nearby_skipped": 0,
    "revgeo_hits": 0,
    "revgeo_misses": 0,
    "route_status_hits": 0,
    "route_status_misses": 0,
}


def _norm_query(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _load_place_cache() -> Dict[str, Dict[str, Any]]:
    global _place_cache
    if _place_cache is not None:
        return _place_cache
    if os.path.exists(PLACE_CACHE_PATH):
        try:
            with open(PLACE_CACHE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                _place_cache = data
                return _place_cache
        except Exception:
            pass
    _place_cache = {}
    return _place_cache


def _save_place_cache() -> None:
    if _place_cache is None:
        return
    try:
        os.makedirs(SESSIONS_DIR, exist_ok=True)
        with open(PLACE_CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(_place_cache, f, indent=2, ensure_ascii=False)
    except Exception as e:
        print(f"[MapsCache] Aviso ao salvar place_cache: {e}", flush=True)


def _trim_mem(d: dict) -> None:
    if len(d) > MAX_MEM_ENTRIES:
        # Remove os 100 itens mais antigos
        for k in list(d.keys())[:100]:
            d.pop(k, None)


def get_cached_place_id(query: str, user_lat: Optional[float], user_lng: Optional[float]) -> Optional[str]:
    cache = _load_place_cache()
    lat_k = round(user_lat, 2) if user_lat is not None else "none"
    lng_k = round(user_lng, 2) if user_lng is not None else "none"
    key = f"{_norm_query(query)}|{lat_k},{lng_k}"
    entry = cache.get(key)
    if entry and (time.time() - entry.get("ts", 0)) < PLACE_ID_TTL_SEC:
        _stats["place_id_hits"] += 1
        return entry.get("place_id")
    _stats["place_id_misses"] += 1
    return None


def set_cached_place_id(query: str, user_lat: Optional[float], user_lng: Optional[float], place_id: str) -> None:
    cache = _load_place_cache()
    lat_k = round(user_lat, 2) if user_lat is not None else "none"
    lng_k = round(user_lng, 2) if user_lng is not None else "none"
    key = f"{_norm_query(query)}|{lat_k},{lng_k}"
    cache[key] = {"place_id": place_id, "ts": time.time()}
    _save_place_cache()


def get_cached_nearby(lat: float, lng: float, raio_geral: float, raio_terminal: float) -> Tuple[bool, Optional[str]]:
    key = f"{round(lat, 4)},{round(lng, 4)}|{int(raio_geral)}|{int(raio_terminal)}"
    entry = _nearby_cache.get(key)
    if entry and (time.time() - entry[0]) < NEARBY_TTL_SEC:
        _stats["nearby_hits"] += 1
        return True, entry[1]
    _stats["nearby_misses"] += 1
    return False, None


def set_cached_nearby(lat: float, lng: float, raio_geral: float, raio_terminal: float, name: Optional[str]) -> None:
    _trim_mem(_nearby_cache)
    key = f"{round(lat, 4)},{round(lng, 4)}|{int(raio_geral)}|{int(raio_terminal)}"
    _nearby_cache[key] = (time.time(), name)


def record_nearby_skipped() -> None:
    _stats["nearby_skipped"] += 1


def get_cached_revgeo(lat: float, lng: float) -> Optional[str]:
    key = f"{round(lat, 4)},{round(lng, 4)}"
    entry = _revgeo_cache.get(key)
    if entry and (time.time() - entry[0]) < REVERSE_GEO_TTL_SEC:
        _stats["revgeo_hits"] += 1
        return entry[1]
    _stats["revgeo_misses"] += 1
    return None


def set_cached_revgeo(lat: float, lng: float, address: str) -> None:
    _trim_mem(_revgeo_cache)
    key = f"{round(lat, 4)},{round(lng, 4)}"
    _revgeo_cache[key] = (time.time(), address)


def record_route_status_hit() -> None:
    _stats["route_status_hits"] += 1


def record_route_status_miss() -> None:
    _stats["route_status_misses"] += 1


def is_raw_street_address(name: str) -> bool:
    """Retorna True se o nome do ponto parece um endereço cru de rua (precisa de referência), False se já é um marco conhecido."""
    low = (name or "").strip().lower()
    if not low:
        return True
    street_prefixes = (
        "rua ", "r. ", "av.", "av ", "avenida ", "rod.", "rod ", "rodovia ",
        "estrada ", "est. ", "alameda ", "al. ", "travessa ", "sp-", "br-",
    )
    return low.startswith(street_prefixes)


def get_cache_stats() -> Dict[str, Any]:
    hits = (
        _stats["place_id_hits"]
        + _stats["nearby_hits"]
        + _stats["nearby_skipped"]
        + _stats["revgeo_hits"]
        + _stats["route_status_hits"]
    )
    misses = (
        _stats["place_id_misses"]
        + _stats["nearby_misses"]
        + _stats["revgeo_misses"]
        + _stats["route_status_misses"]
    )
    total = hits + misses
    hit_rate = round((hits / total) * 100.0, 1) if total > 0 else 0.0
    place_count = len(_load_place_cache())
    return {
        "hits": hits,
        "misses": misses,
        "hit_rate_pct": hit_rate,
        "place_ids_cached": place_count,
        "detail": dict(_stats),
    }


def clear_maps_cache() -> None:
    global _place_cache
    _place_cache = {}
    _nearby_cache.clear()
    _revgeo_cache.clear()
    for k in _stats:
        _stats[k] = 0
    try:
        if os.path.exists(PLACE_CACHE_PATH):
            os.remove(PLACE_CACHE_PATH)
    except Exception:
        pass
