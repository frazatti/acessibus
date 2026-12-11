from google.adk.agents import Agent
import asyncio
import googlemaps
import httpx
from typing import Optional, Union
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv, find_dotenv
import math
import os
import time
import unicodedata

# find_dotenv() busca o arquivo .env navegando para as pastas pais até a raiz
load_dotenv(find_dotenv())

# Carrega eventuais overrides persistidos pelo painel admin (sessions/runtime_env.json)
try:
    from modules.admin import load_runtime_env
    load_runtime_env()
except Exception:
    pass

API_MAPS = os.getenv('GOOGLE_MAPS_KEY')
TEXT_MODEL = os.getenv('TEXT_MODEL', 'gemini-2.5-flash')
AUDIO_MODEL = os.getenv('AUDIO_MODEL', 'gemini-3.1-flash-live-preview')

if not API_MAPS:
    raise ValueError("Erro ao carregar API do maps! Verifique o .env :C")
else:
    print("Chaves carregadas com sucesso")

# Verifica e carrega as chaves de API do Google Maps para acesso aos serviços
gmaps = googlemaps.Client(key=API_MAPS)

# Pool persistente de conexões HTTP/TLS (keep-alive) reutilizado por todas as tools assíncronas
_http_client: Optional[httpx.AsyncClient] = None


def _get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.AsyncClient(
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10, keepalive_expiry=30.0),
            timeout=httpx.Timeout(12.0, connect=5.0),
        )
    return _http_client


async def aclose_http_client() -> None:
    global _http_client
    if _http_client is not None and not _http_client.is_closed:
        await _http_client.aclose()
    _http_client = None


def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))


async def _buscar_referencia_proxima_async(
    lat: float,
    lng: float,
    raio_geral: float = 60.0,
    raio_terminal: float = 150.0,
    nome_atual: str = "",
    client: Optional[httpx.AsyncClient] = None,
) -> Optional[str]:
    """Usa Places API (New) searchNearby assíncrono com cache geográfico (~11m, 24h) e raio restrito."""
    from modules.maps_cache import get_cached_nearby, set_cached_nearby

    hit, cached_val = get_cached_nearby(float(lat), float(lng), raio_geral, raio_terminal)
    if hit:
        return cached_val

    try:
        max_radius = max(float(raio_geral), float(raio_terminal))
        payload = {
            "includedTypes": [
                "bus_station",
                "transit_station",
                "train_station",
                "subway_station",
                "shopping_mall",
                "university",
                "hospital",
                "park",
                "supermarket",
                "church",
                "city_hall",
                "bank",
                "pharmacy",
            ],
            "locationRestriction": {
                "circle": {
                    "center": {"latitude": float(lat), "longitude": float(lng)},
                    "radius": max_radius,
                }
            },
            "rankPreference": "DISTANCE",
            "maxResultCount": 5,
            "languageCode": "pt-BR",
        }
        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": API_MAPS,
            "X-Goog-FieldMask": "places.displayName,places.primaryType,places.types,places.location",
        }

        http_client = client if client is not None else _get_http_client()
        resp = await http_client.post(
            "https://places.googleapis.com/v1/places:searchNearby",
            headers=headers,
            json=payload,
            timeout=6.0,
        )

        if resp.status_code != 200:
            return None

        places = resp.json().get("places") or []
        if not places:
            set_cached_nearby(float(lat), float(lng), raio_geral, raio_terminal, None)
            return None

        transit_types = {"bus_station", "transit_station", "train_station", "subway_station"}
        nome_atual_low = (nome_atual or "").lower()

        def is_valid_name(name: str) -> bool:
            if not name or len(name.strip()) < 4:
                return False
            low = name.strip().lower()
            if low.startswith(("rua ", "r. ", "av.", "avenida ", "rod.", "estrada ")):
                return False
            if nome_atual_low and low in nome_atual_low:
                return False
            return True

        def dist_m(place: dict) -> float:
            loc = place.get("location") or {}
            if loc.get("latitude") is None or loc.get("longitude") is None:
                return max_radius + 1
            return _haversine_m(float(lat), float(lng), float(loc["latitude"]), float(loc["longitude"]))

        for p in places:
            p_types = set(p.get("types") or [])
            if p.get("primaryType") in transit_types or (p_types & transit_types):
                name = (p.get("displayName") or {}).get("text", "")
                if is_valid_name(name) and dist_m(p) <= raio_terminal:
                    set_cached_nearby(float(lat), float(lng), raio_geral, raio_terminal, name)
                    return name

        for p in places:
            name = (p.get("displayName") or {}).get("text", "")
            if is_valid_name(name) and dist_m(p) <= raio_geral:
                set_cached_nearby(float(lat), float(lng), raio_geral, raio_terminal, name)
                return name

        set_cached_nearby(float(lat), float(lng), raio_geral, raio_terminal, None)
        return None
    except Exception as e:
        print(f"[Places Nearby] erro ao buscar referência próxima: {e}", flush=True)
        return None


def _reverse_geocode_sync(lat: float, lng: float) -> Optional[str]:
    resultado = gmaps.reverse_geocode(
        (lat, lng),
        language="pt-BR",
        result_type=["street_address", "premise", "route"],
    )
    if not resultado:
        resultado = gmaps.reverse_geocode((lat, lng), language="pt-BR")
    return resultado[0].get("formatted_address") if resultado else None


async def _reverse_geocode_cached_async(lat: float, lng: float) -> Optional[str]:
    from modules.maps_cache import get_cached_revgeo, set_cached_revgeo

    cached = get_cached_revgeo(float(lat), float(lng))
    if cached:
        return cached
    try:
        addr = await asyncio.to_thread(_reverse_geocode_sync, float(lat), float(lng))
        if addr:
            set_cached_revgeo(float(lat), float(lng), addr)
        return addr
    except Exception as e:
        print(f"Erro no reverse_geocode: {e}", flush=True)
        return None


async def obterLocalizacaoAtual(tool_context=None) -> dict:
    """Obtém a localização atual real do usuário a partir do GPS do dispositivo."""
    print("Buscando localização atual do usuário via GPS...", flush=True)
    if not tool_context or not hasattr(tool_context, "state"):
        return {
            "disponivel": False,
            "erro": "Localização GPS indisponível. Pergunte ao usuário onde ele está (endereço ou ponto de referência e cidade). NUNCA assuma um local padrão."
        }

    lat = tool_context.state.get("user_lat")
    lng = tool_context.state.get("user_lng")

    if lat is None or lng is None or (lat == 0 and lng == 0):
        return {
            "disponivel": False,
            "erro": "Localização GPS ainda não recebida do dispositivo. Pergunte ao usuário onde ele está (endereço ou ponto de referência e cidade). NUNCA assuma um local padrão como São Paulo."
        }

    endereco_res, referencia = await asyncio.gather(
        _reverse_geocode_cached_async(float(lat), float(lng)),
        _buscar_referencia_proxima_async(float(lat), float(lng), raio_geral=50.0, raio_terminal=50.0),
    )
    endereco = endereco_res or f"{lat},{lng}"
    if referencia and referencia.lower() in endereco.lower():
        referencia = None

    accuracy = tool_context.state.get("user_accuracy")
    print(f"GPS resolvido: ({lat}, {lng}) -> {endereco} (ref: {referencia}, acc: {accuracy})", flush=True)
    resp_loc = {
        "disponivel": True,
        "coordenadas_origem": f"{lat},{lng}",
        "endereco": endereco,
    }
    if referencia:
        resp_loc["ponto_referencia_proximo"] = referencia
    if accuracy is not None and float(accuracy) > 80.0:
        resp_loc["precisao_gps_baixa"] = True
        resp_loc["precisao_metros"] = int(round(float(accuracy)))
        resp_loc["aviso_precisao"] = (
            "O sinal do GPS está com precisão baixa neste momento; avise o usuário de forma natural e peça para confirmar se está próximo desse endereço."
        )
    return resp_loc


def _build_waypoint(value: str) -> dict:
    """Converte 'lat,lng' ou place_id para o formato Waypoint da Routes API v2."""
    if "," in value:
        lat_str, lng_str = value.split(",", 1)
        return {
            "location": {
                "latLng": {
                    "latitude": float(lat_str.strip()),
                    "longitude": float(lng_str.strip()),
                }
            }
        }
    return {"placeId": value}


async def buscarPlaceId(endereco: str, tool_context=None) -> Optional[str]:
    print(f"Buscando place id para: {endereco}", flush=True)
    user_lat = None
    user_lng = None
    user_id = None
    if tool_context and hasattr(tool_context, "state"):
        user_id = tool_context.state.get("_user_id")
        u_lat = tool_context.state.get("user_lat")
        u_lng = tool_context.state.get("user_lng")
        if u_lat is not None and u_lng is not None and not (u_lat == 0 and u_lng == 0):
            user_lat = float(u_lat)
            user_lng = float(u_lng)

    # 0. Verifica primeiro nos favoritos salvos do usuário (SQLite local, custo zero de API!)
    if user_id:
        from modules.favorites import find_favorite
        fav = await asyncio.to_thread(find_favorite, str(user_id), endereco)
        if fav:
            if fav.get("place_id"):
                print(f"[Favoritos] '{endereco}' -> '{fav['alias']}' (place_id={fav['place_id']})", flush=True)
                return fav["place_id"]
            if fav.get("lat") is not None and fav.get("lng") is not None:
                coords = f"{fav['lat']},{fav['lng']}"
                print(f"[Favoritos] '{endereco}' -> '{fav['alias']}' ({coords})", flush=True)
                return coords

    from modules.maps_cache import get_cached_place_id, set_cached_place_id

    cached_pid = get_cached_place_id(endereco, user_lat, user_lng)
    if cached_pid:
        print(f"[MapsCache] Place ID em cache para '{endereco}' -> {cached_pid}", flush=True)
        return cached_pid

    # 1. Tenta Places API (New) assíncrona
    try:
        payload = {
            "textQuery": endereco,
            "languageCode": "pt-BR",
            "regionCode": "BR",
            "maxResultCount": 1,
        }
        if user_lat is not None and user_lng is not None:
            payload["locationBias"] = {
                "circle": {
                    "center": {"latitude": user_lat, "longitude": user_lng},
                    "radius": 15000.0,
                }
            }

        t0 = time.perf_counter()
        resp = await _get_http_client().post(
            "https://places.googleapis.com/v1/places:searchText",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": API_MAPS,
                "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress",
            },
            json=payload,
            timeout=10.0,
        )
        from modules.admin import record_latency
        record_latency("maps_places", (time.perf_counter() - t0) * 1000.0)
        if resp.status_code == 200:
            places = resp.json().get("places") or []
            if places and places[0].get("id"):
                place_id = places[0]["id"]
                name = places[0].get("displayName", {}).get("text", endereco)
                set_cached_place_id(endereco, user_lat, user_lng, place_id)
                print(f"[Places API New] '{endereco}' -> {name} ({place_id})", flush=True)
                return place_id
        else:
            print(f"[Places API New] status {resp.status_code}, usando fallback Geocoding: {resp.text[:200]}", flush=True)
    except Exception as e:
        print(f"[Places API New] erro ({e}), usando fallback Geocoding...", flush=True)

    # 2. Fallback automático para Geocoding API (em threadpool para não bloquear event loop)
    try:
        geocode_kwargs = {
            "region": "br",
            "language": "pt-BR",
        }
        if user_lat is not None and user_lng is not None:
            delta = 0.15
            geocode_kwargs["bounds"] = {
                "southwest": {"lat": user_lat - delta, "lng": user_lng - delta},
                "northeast": {"lat": user_lat + delta, "lng": user_lng + delta},
            }

        resultadoGeocode = await asyncio.to_thread(gmaps.geocode, endereco, **geocode_kwargs)
        if not resultadoGeocode:
            return None
        place_id = resultadoGeocode[0]['place_id']
        set_cached_place_id(endereco, user_lat, user_lng, place_id)
        return place_id
    except Exception as e:
        print(f"Erro no geocoding: {e}")
        return None


def _bearing_deg(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dl = math.radians(lng2 - lng1)
    x = math.sin(dl) * math.cos(p2)
    y = math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return (math.degrees(math.atan2(x, y)) + 360.0) % 360.0


def _relative_direction_pt(delta_deg: float) -> str:
    """Converte ângulo relativo (-180..+180) em orientação falada natural."""
    if abs(delta_deg) <= 25:
        return "bem à sua frente"
    if 25 < delta_deg <= 70:
        return "levemente à sua direita"
    if 70 < delta_deg <= 125:
        return "à sua direita"
    if -70 <= delta_deg < -25:
        return "levemente à sua esquerda"
    if -125 <= delta_deg < -70:
        return "à sua esquerda"
    return "atrás de você (dê meia-volta)"


async def _compute_route_distance_eta_async(
    lat1: float, lng1: float, lat2: float, lng2: float, travel_mode: str = "DRIVE"
) -> Optional[dict]:
    """Calcula distância real pelo trajeto das ruas e tempo estimado via Routes API v2 assíncrona."""
    try:
        body: dict = {
            "origin": {"location": {"latLng": {"latitude": float(lat1), "longitude": float(lng1)}}},
            "destination": {"location": {"latLng": {"latitude": float(lat2), "longitude": float(lng2)}}},
            "travelMode": travel_mode,
            "languageCode": "pt-BR",
            "units": "METRIC",
        }
        if travel_mode == "DRIVE":
            use_traffic = (os.getenv("ROUTES_TRAFFIC_AWARE", "false") or "false").lower() == "true"
            body["routingPreference"] = "TRAFFIC_AWARE" if use_traffic else "TRAFFIC_UNAWARE"

        resp = await _get_http_client().post(
            "https://routes.googleapis.com/directions/v2:computeRoutes",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": API_MAPS,
                "X-Goog-FieldMask": "routes.distanceMeters,routes.duration,routes.localizedValues",
            },
            json=body,
            timeout=8.0,
        )
        if resp.status_code == 200:
            routes = resp.json().get("routes") or []
            if routes:
                r0 = routes[0]
                loc = r0.get("localizedValues") or {}
                raw_dur = r0.get("duration", "")
                dur_sec = None
                if isinstance(raw_dur, str) and raw_dur.endswith("s"):
                    try:
                        dur_sec = int(float(raw_dur[:-1]))
                    except ValueError:
                        dur_sec = None
                return {
                    "distancia_metros": r0.get("distanceMeters"),
                    "distancia_texto": (loc.get("distance") or {}).get("text"),
                    "tempo_estimado": (loc.get("duration") or {}).get("text"),
                    "duracao_segundos": dur_sec,
                }
    except Exception as e:
        print(f"[Routes Distance] erro ({travel_mode}): {e}", flush=True)
    return None


def _apply_leg_to_state(state: dict, leg: dict, leg_index: int) -> None:
    """Ativa uma perna de ônibus (baldeação) no state da sessão e zera a máquina de alertas."""
    state["current_leg_index"] = leg_index
    state["current_line"] = leg.get("linha") or ""
    state["predicted_leg_sec"] = leg.get("predicted_leg_sec")
    state["target_lat"] = leg["target_lat"]
    state["target_lng"] = leg["target_lng"]
    state["target_stop_name"] = leg["target_stop_name"]
    state["alert_stage"] = 0
    state["min_distance_seen"] = None
    state["overshoot_alerted"] = False
    state["wrong_way_alerted"] = False
    state["wrong_way_streak"] = 0
    state["boarded_dist_to_target"] = None
    state["last_dist_to_target"] = None
    state["boarding_arrived_alerted"] = False
    state["boarded_at_ts"] = None
    state["telemetry_recorded"] = False
    state.pop("_last_status_route", None)

    if leg.get("target_arrival_time"):
        state["target_arrival_time"] = leg["target_arrival_time"]
    else:
        state.pop("target_arrival_time", None)

    if leg.get("boarding_lat") is not None and leg.get("boarding_lng") is not None:
        state["boarding_lat"] = leg["boarding_lat"]
        state["boarding_lng"] = leg["boarding_lng"]
        state["boarding_stop_name"] = leg.get("boarding_stop_name") or "ponto de embarque"
        state["trip_phase"] = "boarding"
    else:
        state["trip_phase"] = "in_transit"


def _strip_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFD", (text or "").lower())
        if unicodedata.category(ch) != "Mn"
    )


async def buscarHistoricoConversa(termo: str, limite: int = 5, tool_context=None) -> dict:
    """Busca mensagens antigas no histórico completo salvo da conversa atual (útil quando algo saiu da janela recente)."""
    if not tool_context or not hasattr(tool_context, "state"):
        return {"encontrado": False, "erro": "Sessão indisponível."}

    st = tool_context.state
    user_id = st.get("_user_id")
    session_id = st.get("_session_id")
    if not user_id or not session_id:
        return {"encontrado": False, "erro": "Identificador da sessão não disponível."}

    q = _strip_accents(termo).strip()
    if len(q) < 2:
        return {"encontrado": False, "erro": "Informe um termo com pelo menos 2 caracteres para buscar no histórico."}

    from modules.persistence import load_session_history
    saved = await asyncio.to_thread(load_session_history, str(user_id), str(session_id))
    messages = saved.get("messages", []) if isinstance(saved, dict) else (saved if isinstance(saved, list) else [])

    tokens = [tok for tok in q.split() if len(tok) >= 2]
    matches = []
    for idx, msg in enumerate(messages):
        u_txt = str(msg.get("user", ""))
        a_txt = str(msg.get("agent", ""))
        combined = _strip_accents(f"{u_txt} {a_txt}")
        if q in combined or (tokens and all(tok in combined for tok in tokens)):
            matches.append({
                "turno": idx + 1,
                "usuario": u_txt[:220],
                "assistente": a_txt[:350],
            })

    max_res = max(1, min(10, int(limite or 5)))
    # Retorna as ocorrências mais recentes primeiro
    recent_matches = list(reversed(matches[-max_res:]))
    return {
        "encontrado": bool(recent_matches),
        "termo": termo,
        "total_encontrado": len(matches),
        "resultados": recent_matches,
    }


async def salvarLocalFavorito(apelido: str, endereco: Optional[str] = None, tool_context=None) -> dict:
    """Salva um local favorito do usuário (ex: 'Casa', 'Trabalho', 'ASAC'). Se endereco não for informado, usa o GPS atual."""
    if not tool_context or not hasattr(tool_context, "state"):
        return {"ok": False, "erro": "Sessão indisponível."}

    st = tool_context.state
    user_id = str(st.get("_user_id") or "admin")
    lat = None
    lng = None
    place_id = None
    resolved_addr = (endereco or "").strip()

    if not resolved_addr:
        u_lat = st.get("user_lat")
        u_lng = st.get("user_lng")
        if u_lat is None or u_lng is None or (u_lat == 0 and u_lng == 0):
            return {"ok": False, "erro": "GPS atual indisponível. Informe o endereço para salvar o favorito."}
        lat = float(u_lat)
        lng = float(u_lng)
        resolved_addr = (await _reverse_geocode_cached_async(lat, lng)) or f"{lat},{lng}"
    else:
        pid = await buscarPlaceId(resolved_addr, tool_context=tool_context)
        if pid and "," not in pid:
            place_id = pid

    from modules.favorites import save_favorite
    try:
        saved = await asyncio.to_thread(
            save_favorite,
            user_id=user_id,
            alias=apelido,
            address=resolved_addr,
            lat=lat,
            lng=lng,
            place_id=place_id,
        )
        return {"ok": True, "favorito": saved}
    except Exception as e:
        return {"ok": False, "erro": str(e)}


async def listarLocaisFavoritos(tool_context=None) -> dict:
    """Lista todos os locais favoritos salvos pelo usuário (ex: Casa, Trabalho, ASAC)."""
    user_id = str((tool_context.state.get("_user_id") if tool_context and hasattr(tool_context, "state") else None) or "admin")
    from modules.favorites import list_favorites
    items = await asyncio.to_thread(list_favorites, user_id)
    return {"total": len(items), "favoritos": items}


async def removerLocalFavorito(apelido: str, tool_context=None) -> dict:
    """Remove um local favorito salvo pelo apelido."""
    user_id = str((tool_context.state.get("_user_id") if tool_context and hasattr(tool_context, "state") else None) or "admin")
    from modules.favorites import delete_favorite
    removed = await asyncio.to_thread(delete_favorite, user_id, apelido)
    return {"ok": removed, "apelido": apelido}


async def listarViagensRecentes(limite: int = 5, tool_context=None) -> dict:
    """Lista os últimos trajetos calculados pelo usuário (útil para repetir ou planejar a volta)."""
    user_id = str((tool_context.state.get("_user_id") if tool_context and hasattr(tool_context, "state") else None) or "admin")
    from modules.db import list_recent_trips
    trips = await asyncio.to_thread(list_recent_trips, user_id, limite)
    return {"total": len(trips), "viagens": trips}


async def planejarVolta(preferencia: Optional[str] = None, tool_context=None) -> dict:
    """Inverte automaticamente o último trajeto do usuário para voltar ao ponto de origem (ex: 'como eu volto de onde vim?')."""
    user_id = str((tool_context.state.get("_user_id") if tool_context and hasattr(tool_context, "state") else None) or "admin")
    from modules.db import get_last_trip
    last = await asyncio.to_thread(get_last_trip, user_id)
    if not last or last.get("origin_lat") is None or last.get("origin_lng") is None:
        return {
            "disponivel": False,
            "erro": "Ainda não há uma viagem recente salva para inverter. Pergunte ao usuário para onde ele deseja voltar.",
        }

    # Origem da volta: GPS atual (se disponível), senão destino da última viagem
    origem = None
    if tool_context and hasattr(tool_context, "state"):
        u_lat = tool_context.state.get("user_lat")
        u_lng = tool_context.state.get("user_lng")
        if u_lat is not None and u_lng is not None and not (u_lat == 0 and u_lng == 0):
            origem = f"{u_lat},{u_lng}"
    if not origem:
        if last.get("dest_lat") is not None and last.get("dest_lng") is not None:
            origem = f"{last['dest_lat']},{last['dest_lng']}"
        else:
            return {"disponivel": False, "erro": "GPS atual indisponível para calcular a rota de volta."}

    destino = f"{last['origin_lat']},{last['origin_lng']}"
    rota = await buscarHorarios(origem, destino, preferencia=preferencia, tool_context=tool_context)
    if not rota:
        return {"disponivel": False, "erro": "Não foi possível calcular uma rota de volta no momento."}
    if isinstance(rota, dict):
        rota["volta_para"] = last.get("origin_label", "origem anterior")
    return rota


async def agendarLembreteSaida(
    linha: Optional[str] = None,
    minutos_daqui: Optional[int] = None,
    horario_onibus: Optional[str] = None,
    minutos_antecedencia: int = 10,
    ponto_embarque: Optional[str] = None,
    mensagem: Optional[str] = None,
    tool_context=None,
) -> dict:
    """Agenda um lembrete de saída no scheduler do backend (custo zero de tokens). Pode calcular automaticamente pela tabela oficial da Urbes + caminhada."""
    from datetime import timedelta
    from modules.db import create_reminder_db
    from modules.time_utils import now_br

    st = tool_context.state if (tool_context and hasattr(tool_context, "state")) else {}
    user_id = str(st.get("_user_id") or "admin")
    session_id = st.get("_session_id")
    now_dt = now_br()
    line_clean = (linha or st.get("current_line") or "").strip()
    stop_clean = (ponto_embarque or st.get("boarding_stop_name") or "").strip()
    dep_hhmm = (horario_onibus or "").strip()

    # Estima tempo de caminhada real se houver GPS + ponto de embarque na sessão
    walk_min = None
    if st.get("user_lat") and st.get("user_lng") and st.get("boarding_lat") and st.get("boarding_lng"):
        w_info = await _compute_route_distance_eta_async(
            float(st["user_lat"]), float(st["user_lng"]),
            float(st["boarding_lat"]), float(st["boarding_lng"]),
            travel_mode="WALK",
        )
        if w_info and w_info.get("duracao_segundos"):
            walk_min = max(1, int(round(w_info["duracao_segundos"] / 60.0)))

    lead_min = (walk_min + 4) if walk_min is not None else max(3, min(60, int(minutos_antecedencia or 10)))
    trigger_dt = None

    if minutos_daqui is not None and int(minutos_daqui) >= 1:
        trigger_dt = now_dt + timedelta(minutes=int(minutos_daqui))
    else:
        # Se informou linha mas não horário, consulta próximas saídas oficiais da Urbes
        candidate_times = []
        if dep_hhmm:
            candidate_times = [dep_hhmm]
        elif line_clean:
            from modules.urbes import get_urbes_line_schedule
            sched = await asyncio.to_thread(get_urbes_line_schedule, line_clean, now_dt)
            if sched and sched.get("proximas_saidas"):
                line_clean = sched.get("linha") or line_clean
                all_t = sorted({t for times in sched["proximas_saidas"].values() for t in times})
                candidate_times = all_t

        for hhmm in candidate_times:
            try:
                hh, mm = [int(x) for x in hhmm.split(":", 1)]
                cand_dep = now_dt.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if cand_dep <= now_dt:
                    cand_dep += timedelta(days=1)
                cand_trig = cand_dep - timedelta(minutes=lead_min)
                if cand_trig > now_dt + timedelta(seconds=30):
                    trigger_dt = cand_trig
                    dep_hhmm = hhmm
                    break
            except Exception:
                continue

    if trigger_dt is None:
        return {
            "ok": False,
            "erro": "Não encontrei um horário futuro válido para agendar o lembrete. Informe em quantos minutos deseja ser avisado ou o horário do ônibus (ex: 14:30).",
        }

    msg_final = (mensagem or "").strip()
    if not msg_final:
        linha_txt = f" da linha {line_clean}" if line_clean else ""
        ponto_txt = f" até {stop_clean}" if stop_clean else " até o ponto"
        hor_txt = f" (saída prevista às {dep_hhmm})" if dep_hhmm else ""
        msg_final = f"Hora de sair! Caminhe{ponto_txt} para pegar o ônibus{linha_txt}{hor_txt}."

    try:
        saved = await asyncio.to_thread(
            create_reminder_db,
            user_id=user_id,
            trigger_at=int(trigger_dt.timestamp()),
            message=msg_final,
            session_id=str(session_id) if session_id else None,
            line_code=line_clean,
            stop_name=stop_clean,
            departure_time=dep_hhmm,
        )
        return {
            "ok": True,
            "lembrete": saved,
            "horario_aviso": saved["trigger_time_local"],
            "horario_onibus": dep_hhmm or None,
            "antecedencia_min": lead_min if dep_hhmm else None,
        }
    except Exception as e:
        return {"ok": False, "erro": str(e)}


async def listarLembretes(tool_context=None) -> dict:
    """Lista os lembretes de saída pendentes agendados pelo usuário."""
    user_id = str((tool_context.state.get("_user_id") if tool_context and hasattr(tool_context, "state") else None) or "admin")
    from modules.db import list_reminders_db
    items = await asyncio.to_thread(list_reminders_db, user_id, "pending")
    return {"total": len(items), "lembretes": items}


async def cancelarLembrete(lembrete_id: int, tool_context=None) -> dict:
    """Cancela um lembrete de saída pendente pelo ID."""
    user_id = str((tool_context.state.get("_user_id") if tool_context and hasattr(tool_context, "state") else None) or "admin")
    from modules.db import cancel_reminder_db
    ok = await asyncio.to_thread(cancel_reminder_db, user_id, int(lembrete_id))
    return {"ok": ok, "lembrete_id": int(lembrete_id)}


async def consultarClimaAtual(tool_context=None) -> dict:
    """Consulta temperatura, condição atual e probabilidade de chuva nas próximas horas via Open-Meteo usando o GPS atual do usuário."""
    if not tool_context or not hasattr(tool_context, "state"):
        return {"disponivel": False, "erro": "Localização GPS indisponível para consultar o clima."}

    st = tool_context.state
    u_lat = st.get("user_lat")
    u_lng = st.get("user_lng")
    if u_lat is None or u_lng is None or (u_lat == 0 and u_lng == 0):
        return {
            "disponivel": False,
            "erro": "Localização GPS ainda não disponível. Não assuma uma cidade padrão; avise o usuário que o GPS está carregando.",
        }

    from modules.weather import get_weather_async
    info = await get_weather_async(float(u_lat), float(u_lng), client=_get_http_client())
    if not info:
        return {"disponivel": False, "erro": "Não foi possível consultar a previsão do tempo no momento."}
    return {"disponivel": True, **info}


async def obterDataHoraAtual() -> dict:
    """Retorna a data, hora exata, dia da semana e status de feriado no fuso horário de Brasília/Sorocaba (America/Sao_Paulo)."""
    from modules.time_utils import DEFAULT_TZ_NAME, now_br
    from modules.urbes import _get_current_day_key

    dt = now_br()
    dias_semana = [
        "segunda-feira",
        "terça-feira",
        "quarta-feira",
        "quinta-feira",
        "sexta-feira",
        "sábado",
        "domingo",
    ]
    day_key, holiday_name = _get_current_day_key(dt)
    res = {
        "hora_atual": dt.strftime("%H:%M"),
        "data_atual": dt.strftime("%d/%m/%Y"),
        "data_iso": dt.date().isoformat(),
        "dia_semana": dias_semana[dt.weekday()],
        "tipo_dia_urbes": day_key,
        "fuso_horario": DEFAULT_TZ_NAME,
    }
    if holiday_name:
        res["feriado"] = holiday_name
    return res


async def avancarProximaEtapa(tool_context=None) -> dict:
    """Avança manualmente o acompanhamento de viagem para o próximo ônibus em rotas com baldeação."""
    if not tool_context or not hasattr(tool_context, "state"):
        return {"ok": False, "erro": "Sessão indisponível."}

    st = tool_context.state
    legs = st.get("transit_legs") or []
    idx = int(st.get("current_leg_index", 0))
    if not legs or idx + 1 >= len(legs):
        return {"ok": False, "mensagem": "Não há próxima etapa de baldeação nesta viagem."}

    next_leg = legs[idx + 1]
    _apply_leg_to_state(st, next_leg, idx + 1)
    return {
        "ok": True,
        "etapa_atual": idx + 2,
        "total_etapas": len(legs),
        "linha": next_leg.get("linha", ""),
        "ponto_embarque": next_leg.get("boarding_stop_name", ""),
        "ponto_descida": next_leg.get("target_stop_name", ""),
    }


async def consultarItinerarioUrbes(linha: str, filtro_rua: Optional[str] = None) -> dict:
    """Consulta terminal, plataforma, ponto de embarque e ruas do itinerário oficial da Urbes (Sorocaba)."""
    from modules.urbes import get_urbes_itinerary
    info = await asyncio.to_thread(get_urbes_itinerary, linha)
    if not info:
        return {
            "encontrada": False,
            "erro": f"Não encontrei o itinerário da linha '{linha}' na Urbes (Sorocaba).",
        }

    resultado = {
        "encontrada": True,
        "fonte": info["fonte"],
        "linha": info["linha"],
        "nome_linha": info["nome_linha"],
        "terminal": info.get("terminal", ""),
        "plataforma": info.get("plataforma", ""),
        "ponto": info.get("ponto", ""),
        "empresa": info.get("empresa", ""),
    }

    if filtro_rua and filtro_rua.strip():
        q = filtro_rua.strip().lower()
        match_ida = [r for r in info.get("ruas_ida", []) if q in r.lower()]
        match_volta = [r for r in info.get("ruas_volta", []) if q in r.lower()]
        resultado["passa_no_local"] = bool(match_ida or match_volta)
        resultado["trechos_ida"] = match_ida[:5]
        resultado["trechos_volta"] = match_volta[:5]
    else:
        resultado["sentido_ida"] = info.get("sentido_ida", "")
        resultado["principais_vias_ida"] = info.get("ruas_ida", [])[:12]
        resultado["sentido_volta"] = info.get("sentido_volta", "")
        resultado["principais_vias_volta"] = info.get("ruas_volta", [])[:12]

    return resultado


async def orientarDirecaoPonto(tool_context=None) -> dict:
    """Informa para qual lado o usuário deve virar (frente, direita, esquerda, atrás) para ir até o ponto de embarque, priorizando trajetória real de movimento sobre a bússola."""
    if not tool_context or not hasattr(tool_context, "state"):
        return {"disponivel": False, "erro": "Sessão sem dados de GPS."}

    st = tool_context.state
    u_lat = st.get("user_lat")
    u_lng = st.get("user_lng")
    if u_lat is None or u_lng is None or (u_lat == 0 and u_lng == 0):
        return {"disponivel": False, "erro": "Localização GPS do usuário ainda não disponível."}

    dest_lat = st.get("boarding_lat") or st.get("target_lat")
    dest_lng = st.get("boarding_lng") or st.get("target_lng")
    dest_nome = st.get("boarding_stop_name") or st.get("target_stop_name") or "ponto de ônibus"
    if dest_lat is None or dest_lng is None:
        return {"disponivel": False, "erro": "Nenhum ponto de embarque definido ainda. Calcule uma rota primeiro."}

    alvo_bearing = _bearing_deg(float(u_lat), float(u_lng), float(dest_lat), float(dest_lng))
    dist_reta = int(_haversine_m(float(u_lat), float(u_lng), float(dest_lat), float(dest_lng)))
    walk_info = await _compute_route_distance_eta_async(float(u_lat), float(u_lng), float(dest_lat), float(dest_lng), travel_mode="WALK")

    now = time.time()
    mov_bearing = st.get("movement_bearing")
    mov_ts = float(st.get("movement_ts") or 0)
    compass = st.get("user_heading")

    fonte_orientacao = None
    ref_heading = None
    observacao = None

    if mov_bearing is not None and (now - mov_ts) <= 45.0:
        ref_heading = float(mov_bearing)
        fonte_orientacao = "trajetoria_movimento"
        if compass is not None:
            diff_sensors = abs(((float(compass) - ref_heading + 180.0) % 360.0) - 180.0)
            if diff_sensors > 45.0:
                observacao = "A bússola do celular apresentou desvio, então a orientação foi confirmada pela sua trajetória real de caminhada."
    elif compass is not None:
        ref_heading = float(compass)
        fonte_orientacao = "bussola_celular"
        observacao = "Orientação baseada na bússola (parado). Se quiser maior precisão, dê alguns passos para confirmar pela trajetória."

    res = {
        "disponivel": True,
        "ponto_alvo": dest_nome,
        "distancia_caminhada": walk_info["distancia_texto"] if walk_info and walk_info.get("distancia_texto") else f"{dist_reta} metros",
        "tempo_caminhada": walk_info["tempo_estimado"] if walk_info and walk_info.get("tempo_estimado") else None,
    }

    if ref_heading is not None:
        delta = ((alvo_bearing - ref_heading + 180.0) % 360.0) - 180.0
        res["direcao_relativa"] = _relative_direction_pt(delta)
        res["angulo_ajuste_graus"] = int(round(delta))
        res["fonte_orientacao"] = fonte_orientacao
        if observacao:
            res["observacao"] = observacao
    else:
        res["direcao_relativa"] = "indisponivel"
        res["observacao"] = "Bússola indisponível e ainda sem deslocamento suficiente. Caminhe alguns metros para detectar sua direção."

    return res


async def statusViagem(tool_context=None) -> dict:
    """Informa onde o usuário está agora e a distância real pelo trajeto das ruas (não linha reta) e tempo estimado até o ponto de descida."""
    if not tool_context or not hasattr(tool_context, "state"):
        return {"disponivel": False, "erro": "Sessão sem dados de viagem."}

    st = tool_context.state
    u_lat = st.get("user_lat")
    u_lng = st.get("user_lng")
    if u_lat is None or u_lng is None or (u_lat == 0 and u_lng == 0):
        return {"disponivel": False, "erro": "Localização GPS atual indisponível."}

    t_lat = st.get("target_lat")
    t_lng = st.get("target_lng")
    t_nome = st.get("target_stop_name") or "ponto de descida"

    from modules.maps_cache import record_route_status_hit, record_route_status_miss

    if t_lat is None or t_lng is None:
        endereco_atual = await _reverse_geocode_cached_async(float(u_lat), float(u_lng))
        return {
            "disponivel": True,
            "viagem_ativa": False,
            "local_atual": endereco_atual or f"{u_lat},{u_lng}",
            "mensagem": "Nenhum destino de viagem definido ainda.",
        }

    now_ts = time.time()
    last_sr = st.get("_last_status_route")
    use_cached_route = (
        isinstance(last_sr, dict)
        and last_sr.get("target_lat") == t_lat
        and last_sr.get("target_lng") == t_lng
        and (now_ts - float(last_sr.get("ts", 0))) < 45.0
        and _haversine_m(float(u_lat), float(u_lng), float(last_sr["lat"]), float(last_sr["lng"])) < 100.0
    )

    if use_cached_route:
        record_route_status_hit()
        endereco_atual = await _reverse_geocode_cached_async(float(u_lat), float(u_lng))
        route_info = last_sr.get("route_info")
    else:
        record_route_status_miss()
        endereco_atual, route_info = await asyncio.gather(
            _reverse_geocode_cached_async(float(u_lat), float(u_lng)),
            _compute_route_distance_eta_async(float(u_lat), float(u_lng), float(t_lat), float(t_lng), travel_mode="DRIVE"),
        )
        if route_info:
            st["_last_status_route"] = {
                "ts": now_ts,
                "lat": float(u_lat),
                "lng": float(u_lng),
                "target_lat": t_lat,
                "target_lng": t_lng,
                "route_info": route_info,
            }

    dist_reta = int(_haversine_m(float(u_lat), float(u_lng), float(t_lat), float(t_lng)))
    dist_m = route_info["distancia_metros"] if route_info and route_info.get("distancia_metros") is not None else dist_reta

    tempo_onibus = None
    if route_info and route_info.get("duracao_segundos") is not None:
        if dist_m > 500:
            from modules.db import get_empirical_line_factor
            fator = await asyncio.to_thread(get_empirical_line_factor, str(st.get("current_line") or ""), 1.3)
        else:
            fator = 1.0
        mins = max(1, int(round((route_info["duracao_segundos"] * fator) / 60.0)))
        tempo_onibus = f"cerca de {mins} minuto" if mins == 1 else f"cerca de {mins} minutos"

    legs = st.get("transit_legs") or []
    idx = int(st.get("current_leg_index", 0))
    resp_status = {
        "disponivel": True,
        "viagem_ativa": True,
        "fase_viagem": "caminhando_para_embarque" if st.get("trip_phase") == "boarding" else "no_onibus",
        "local_atual": endereco_atual or f"{u_lat},{u_lng}",
        "ponto_descida": t_nome,
        "distancia_trajeto": route_info["distancia_texto"] if route_info and route_info.get("distancia_texto") else f"{dist_reta} metros",
        "distancia_metros_trajeto": dist_m,
        "tempo_estimado_onibus": tempo_onibus or (route_info["tempo_estimado"] if route_info else None),
        "tempo_transito_direto": route_info["tempo_estimado"] if route_info else None,
        "calculo": "trajeto_real_com_transito" if route_info else "linha_reta_fallback",
    }
    if len(legs) > 1:
        resp_status["etapa_baldeacao"] = f"{idx + 1} de {len(legs)}"
    if st.get("target_arrival_time"):
        resp_status["horario_previsto_chegada"] = st["target_arrival_time"]
    return resp_status


async def consultarHorariosUrbes(linha: str) -> dict:
    """Consulta a tabela oficial de horários da Urbes (Sorocaba) para uma linha específica (com cache de 24h)."""
    from modules.urbes import get_urbes_line_schedule
    res = await asyncio.to_thread(get_urbes_line_schedule, linha)
    if not res:
        return {
            "encontrada": False,
            "erro": f"Não encontrei a linha '{linha}' na tabela oficial da Urbes (Sorocaba).",
        }
    return {"encontrada": True, **res}


def _parse_route_time(value: str) -> datetime:
    from modules.time_utils import APP_TZ

    if "T" not in value and " " not in value:
        raise ValueError("Informe data e hora completas.")
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=APP_TZ)
    return parsed.astimezone(APP_TZ)


def _transit_stop_time(step: dict, field: str) -> Optional[datetime]:
    details = step.get("transitDetails") or {}
    value = (details.get("stopDetails") or {}).get(field)
    try:
        return _parse_route_time(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _local_stop_label(step: dict, field: str) -> str:
    dt = _transit_stop_time(step, field)
    if dt:
        return dt.strftime("%H:%M")
    localized = (step.get("transitDetails") or {}).get("localizedValues") or {}
    clock = (localized.get(field) or {}).get("time") or {}
    return clock.get("text") or ""


def _route_v2_times(route: dict) -> Optional[tuple[datetime, datetime]]:
    leg = (route.get("legs") or [{}])[0]
    steps = leg.get("steps") or []
    transit = [i for i, step in enumerate(steps) if step.get("travelMode") == "TRANSIT"]
    if not transit:
        return None
    first, last = transit[0], transit[-1]
    boarding = _transit_stop_time(steps[first], "departureTime")
    alighting = _transit_stop_time(steps[last], "arrivalTime")
    if not boarding or not alighting or boarding > alighting:
        return None

    def walking_time(walking_steps: list[dict]) -> timedelta:
        seconds = sum(float(step["staticDuration"].removesuffix("s")) for step in walking_steps)
        return timedelta(seconds=seconds)

    try:
        leave_origin = boarding - walking_time(steps[:first])
        arrive_at_destination = alighting + walking_time(steps[last + 1:])
        return leave_origin, arrive_at_destination
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _legacy_leg_times(leg: dict) -> Optional[tuple[datetime, datetime]]:
    from modules.time_utils import fromtimestamp_br

    try:
        return (
            fromtimestamp_br(leg["departure_time"]["value"]),
            fromtimestamp_br(leg["arrival_time"]["value"]),
        )
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None


def _localize_legacy_times(item: dict) -> None:
    from modules.time_utils import DEFAULT_TZ_NAME, fromtimestamp_br

    for field in ("departure_time", "arrival_time"):
        clock = item.get(field) or {}
        try:
            local_time = fromtimestamp_br(clock["value"])
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            continue
        clock["text"] = local_time.strftime("%H:%M")
        clock["time_zone"] = DEFAULT_TZ_NAME


def _route_time_labels(times: tuple[datetime, datetime]) -> dict:
    departure, arrival = times
    return {
        "saida_origem_local": departure.isoformat(timespec="minutes"),
        "chegada_destino_local": arrival.isoformat(timespec="minutes"),
    }


async def _enrich_transit_step_async(step: dict, client: httpx.AsyncClient) -> tuple[dict, Optional[dict]]:
    """Enriquece um passo TRANSIT em paralelo (Places Nearby embarque/desembarque + Urbes horários/itinerário)."""
    from modules.maps_cache import is_raw_street_address, record_nearby_skipped
    from modules.time_utils import now_br
    from modules.urbes import get_urbes_line_schedule, get_urbes_itinerary

    step_dur = (step.get("localizedValues") or {}).get("staticDuration", {}).get("text", "")
    td = step.get("transitDetails") or {}
    sd = td.get("stopDetails") or {}

    dep_stop_obj = sd.get("departureStop") or {}
    dep_stop = dep_stop_obj.get("name", "")
    dep_latlng = (dep_stop_obj.get("location") or {}).get("latLng") or {}

    arr_stop_obj = sd.get("arrivalStop") or {}
    arr_stop = arr_stop_obj.get("name", "")
    arr_latlng = (arr_stop_obj.get("location") or {}).get("latLng") or {}

    line = td.get("transitLine") or {}
    line_name = line.get("nameShort") or line.get("name") or ""
    boarding_time = _transit_stop_time(step, "departureTime")
    dep_time = _local_stop_label(step, "departureTime")
    arr_time = _local_stop_label(step, "arrivalTime")

    async def _noop():
        return None

    # Dispara todas as consultas independentes EM PARALELO
    if dep_latlng.get("latitude") is not None and is_raw_street_address(dep_stop):
        dep_ref_task = _buscar_referencia_proxima_async(
            dep_latlng["latitude"], dep_latlng["longitude"], raio_geral=60.0, raio_terminal=150.0, nome_atual=dep_stop, client=client
        )
    else:
        if dep_latlng.get("latitude") is not None:
            record_nearby_skipped()
        dep_ref_task = _noop()

    if arr_latlng.get("latitude") is not None and is_raw_street_address(arr_stop):
        arr_ref_task = _buscar_referencia_proxima_async(
            arr_latlng["latitude"], arr_latlng["longitude"], raio_geral=60.0, raio_terminal=150.0, nome_atual=arr_stop, client=client
        )
    else:
        if arr_latlng.get("latitude") is not None:
            record_nearby_skipped()
        arr_ref_task = _noop()

    urbes_sched_task = asyncio.to_thread(get_urbes_line_schedule, line_name, boarding_time) if line_name else _noop()
    urbes_itin_task = asyncio.to_thread(get_urbes_itinerary, line_name) if line_name else _noop()

    dep_ref, arr_ref, urbes_info, itin_info = await asyncio.gather(
        dep_ref_task, arr_ref_task, urbes_sched_task, urbes_itin_task
    )

    # Normaliza código da linha pelo código oficial da Urbes (ex: GTFS 'T30' -> '30')
    official_line = (urbes_info or {}).get("linha") or (itin_info or {}).get("linha")
    if official_line:
        line_name = official_line

    passo_onibus: dict = {
        "modo": "ONIBUS",
        "linha": line_name,
        "sentido": td.get("headsign", ""),
        "ponto_embarque": dep_stop,
        "horario_embarque": dep_time,
        "ponto_desembarque": arr_stop,
        "horario_desembarque": arr_time,
        "numero_paradas": td.get("stopCount"),
        "duracao": step_dur,
    }
    if dep_ref and dep_ref.lower() not in dep_stop.lower():
        passo_onibus["referencia_embarque"] = dep_ref
    if arr_ref and arr_ref.lower() not in arr_stop.lower():
        passo_onibus["referencia_desembarque"] = arr_ref
    if urbes_info:
        horarios_urbes: dict = {
            "hora_referencia": urbes_info["hora_referencia"],
            "tipo_dia": urbes_info["tipo_dia"],
            "proximas_saidas": urbes_info["proximas_saidas"],
        }
        if urbes_info.get("feriado"):
            horarios_urbes["feriado"] = urbes_info["feriado"]
        passo_onibus["horarios_oficiais_urbes"] = horarios_urbes
    if itin_info:
        plat = (itin_info.get("plataforma") or "").strip()
        ponto = (itin_info.get("ponto") or "").strip()
        if plat and plat != "-":
            passo_onibus["plataforma_urbes"] = plat
        if ponto and ponto != "-":
            passo_onibus["ponto_urbes"] = ponto

    # Consulta telemetria histórica anonimizada (mediana ponderada com decaimento 14d, P25–P75 e fallback por velocidade da linha)
    try:
        from modules.db import get_empirical_segment_eta
        from modules.urbes import _get_current_day_key
        now_local = boarding_time or now_br()
        day_type, _ = _get_current_day_key(now_local)
        emp = await asyncio.to_thread(
            get_empirical_segment_eta,
            line_name,
            dep_stop,
            arr_stop,
            day_type,
            now_local.hour,
            step.get("distanceMeters"),
        )
        if emp:
            if emp["p25_min"] != emp["p75_min"]:
                passo_onibus["tempo_real_historico"] = (
                    f"normalmente entre {emp['p25_min']} e {emp['p75_min']} minutos "
                    f"(mediana {emp['median_min']} min, baseado em {emp['samples']} viagens reais)"
                )
            else:
                passo_onibus["tempo_real_historico"] = (
                    f"cerca de {emp['median_min']} minutos (baseado em {emp['samples']} viagens reais)"
                )
    except Exception:
        pass

    raw_step_dur = step.get("staticDuration", "")
    predicted_sec = None
    if isinstance(raw_step_dur, str) and raw_step_dur.endswith("s"):
        try:
            predicted_sec = int(float(raw_step_dur[:-1]))
        except ValueError:
            predicted_sec = None

    leg_meta = None
    if arr_latlng.get("latitude") is not None:
        stop_label = arr_ref if (arr_ref and is_raw_street_address(arr_stop)) else (arr_stop or "ponto de descida")
        leg_meta = {
            "linha": line_name,
            "predicted_leg_sec": predicted_sec,
            "boarding_stop_name": dep_ref or dep_stop,
            "boarding_lat": dep_latlng.get("latitude"),
            "boarding_lng": dep_latlng.get("longitude"),
            "target_stop_name": stop_label,
            "target_lat": arr_latlng["latitude"],
            "target_lng": arr_latlng["longitude"],
            "target_arrival_time": arr_time or None,
        }

    return passo_onibus, leg_meta


_ROUTE_PREF_ALIASES = {
    "BALANCED": "BALANCED",
    "EQUILIBRADA": "BALANCED",
    "EQUILIBRIO": "BALANCED",
    "PADRAO": "BALANCED",
    "LESS_WALKING": "LESS_WALKING",
    "MENOS_CAMINHADA": "LESS_WALKING",
    "ANDAR_MENOS": "LESS_WALKING",
    "FEWER_TRANSFERS": "FEWER_TRANSFERS",
    "MENOS_BALDEACOES": "FEWER_TRANSFERS",
    "SEM_BALDEACAO": "FEWER_TRANSFERS",
    "DIRETO": "FEWER_TRANSFERS",
    "FASTEST": "FASTEST",
    "MAIS_RAPIDA": "FASTEST",
    "RAPIDA": "FASTEST",
    "MAIS_RAPIDO": "FASTEST",
}


def _normalize_route_pref(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    key = (
        str(raw)
        .strip()
        .upper()
        .replace(" ", "_")
        .replace("-", "_")
        .replace("Ã", "A")
        .replace("Á", "A")
        .replace("Ç", "C")
        .replace("Õ", "O")
        .replace("Í", "I")
    )
    return _ROUTE_PREF_ALIASES.get(key)


async def _load_user_preferences(tool_context) -> dict:
    """Lê preferências do usuário do state da sessão (ou carrega do SQLite se ausente)."""
    if tool_context and hasattr(tool_context, "state"):
        cached = tool_context.state.get("user_preferences")
        if isinstance(cached, dict):
            return cached
        uid = tool_context.state.get("_user_id")
        if uid:
            from modules.db import get_user_preferences_db
            prefs = await asyncio.to_thread(get_user_preferences_db, str(uid))
            tool_context.state["user_preferences"] = prefs
            return prefs
    return {}


async def obterPreferenciasUsuario(tool_context=None) -> dict:
    """Consulta as preferências salvas do usuário (preferência de rota e distância máxima de caminhada confortável)."""
    prefs = await _load_user_preferences(tool_context)
    return {
        "preferencia_configurada": bool(prefs.get("preferencia_rota")),
        "preferencia_rota": prefs.get("preferencia_rota"),
        "distancia_max_caminhada_m": prefs.get("distancia_max_caminhada_m", 400),
        "preferencias": prefs,
    }


async def atualizarPreferenciasUsuario(
    preferencia_rota: Optional[str] = None,
    distancia_max_caminhada_m: Optional[int] = None,
    tool_context=None,
) -> dict:
    """Salva ou atualiza as preferências de viagem do usuário no perfil persistente.

    Args:
        preferencia_rota: BALANCED (equilibrada), LESS_WALKING (andar menos), FEWER_TRANSFERS (menos baldeações) ou FASTEST (chegar mais rápido).
        distancia_max_caminhada_m: Distância máxima de caminhada confortável em metros (entre 100 e 2000; padrão 400).
    """
    updates: dict = {}
    if preferencia_rota is not None:
        norm = _normalize_route_pref(preferencia_rota)
        if not norm:
            return {
                "erro": "Preferência inválida. Use BALANCED, LESS_WALKING, FEWER_TRANSFERS ou FASTEST.",
            }
        updates["preferencia_rota"] = norm
    if distancia_max_caminhada_m is not None:
        try:
            dist_val = max(100, min(2000, int(distancia_max_caminhada_m)))
            updates["distancia_max_caminhada_m"] = dist_val
        except (TypeError, ValueError):
            return {"erro": "Informe a distância máxima de caminhada em metros (ex: 400)."}

    if not updates:
        return {"erro": "Nenhuma preferência informada para atualizar."}

    user_id = str((tool_context.state.get("_user_id") if tool_context and hasattr(tool_context, "state") else None) or "admin")
    from modules.db import update_user_preferences_db
    merged = await asyncio.to_thread(update_user_preferences_db, user_id, updates)
    if tool_context and hasattr(tool_context, "state"):
        tool_context.state["user_preferences"] = merged
    return {
        "salvo": True,
        "preferencia_rota": merged.get("preferencia_rota"),
        "distancia_max_caminhada_m": merged.get("distancia_max_caminhada_m", 400),
        "preferencias": merged,
    }


def _parse_duration_seconds(raw: Optional[str]) -> Optional[float]:
    if not raw or not isinstance(raw, str):
        return None
    val = raw.strip()
    if val.endswith("s"):
        try:
            return float(val[:-1])
        except ValueError:
            return None
    return None


def _extract_route_v2_metrics(route: dict, times: Optional[tuple], now: datetime) -> dict:
    """Extrai métricas objetivas de uma rota da Routes API v2 para pontuação e comparação."""
    leg = (route.get("legs") or [{}])[0]
    steps = leg.get("steps") or []
    walk_meters = 0
    transit_count = 0
    for step in steps:
        mode = step.get("travelMode")
        if mode == "WALK":
            walk_meters += int(step.get("distanceMeters") or 0)
        elif mode == "TRANSIT":
            transit_count += 1

    dur_sec = _parse_duration_seconds(route.get("duration"))
    duration_min = (dur_sec / 60.0) if dur_sec is not None else 0.0
    if times and len(times) == 2 and times[1] is not None:
        arrival_offset_min = max(0.0, (times[1] - now).total_seconds() / 60.0)
    else:
        arrival_offset_min = duration_min

    return {
        "walk_meters": walk_meters,
        "transit_count": transit_count,
        "transfers": max(0, transit_count - 1),
        "duration_min": round(duration_min, 1),
        "arrival_offset_min": round(arrival_offset_min, 1),
    }


def _score_route_v2(
    metrics: dict,
    pref: str,
    max_walk_m: int = 400,
    is_raining: bool = False,
) -> float:
    """Calcula pontuação (menor = melhor) equilibrando chegada, baldeações e caminhada confortável."""
    arrival_min = float(metrics.get("arrival_offset_min", 0.0))
    transfers = int(metrics.get("transfers", 0))
    walk_m = int(metrics.get("walk_meters", 0))

    eff_max_walk = max(150, int(max_walk_m * 0.65)) if is_raining else max(100, int(max_walk_m))
    excess_walk_m = max(0, walk_m - eff_max_walk)
    walk_weight = 2.2 if is_raining else 1.5

    if pref == "FASTEST":
        return arrival_min + transfers * 2.0
    if pref == "FEWER_TRANSFERS":
        return transfers * 25.0 + arrival_min + (excess_walk_m / 100.0) * 1.0
    if pref == "LESS_WALKING":
        return (walk_m / 100.0) * (4.8 if is_raining else 4.0) + arrival_min + transfers * 6.0
    # BALANCED (padrão): chegada + penalidade por baldeação (~11 min) + caminhada acima do confortável
    return arrival_min + transfers * 11.0 + (excess_walk_m / 100.0) * walk_weight


def _build_route_tradeoff(main_m: dict, alt_m: dict) -> dict:
    """Compara a rota alternativa com a principal para o agente oferecer escolha quando houver trade-off real."""
    diff_min = round(float(alt_m["arrival_offset_min"]) - float(main_m["arrival_offset_min"]))
    diff_walk_m = int(alt_m["walk_meters"]) - int(main_m["walk_meters"])
    diff_transfers = int(alt_m["transfers"]) - int(main_m["transfers"])

    parts: list[str] = []
    if diff_min <= -4:
        parts.append(f"chega {abs(diff_min)} min antes")
    elif diff_min >= 4:
        parts.append(f"chega {diff_min} min depois")
    else:
        parts.append("chega no mesmo horário aproximado")

    if diff_transfers < 0:
        if alt_m["transfers"] == 0:
            parts.append("sem baldeação")
        else:
            parts.append(f"com {abs(diff_transfers)} baldeação a menos")
    elif diff_transfers > 0:
        parts.append(f"com {diff_transfers} baldeação a mais")

    if diff_walk_m <= -150:
        parts.append(f"anda {abs(diff_walk_m)} m a menos")
    elif diff_walk_m >= 150:
        parts.append(f"anda {diff_walk_m} m a mais")

    # Trade-off é relevante quando a alternativa traz pelo menos uma vantagem clara (tempo, menos baldeação ou menos caminhada)
    tradeoff_relevante = (
        diff_min <= -5
        or diff_transfers < 0
        or diff_walk_m <= -150
    )

    return {
        "chegada_diferenca_min": diff_min,
        "caminhada_diferenca_m": diff_walk_m,
        "baldeacoes_diferenca": diff_transfers,
        "tradeoff_relevante": tradeoff_relevante,
        "resumo_comparacao": ", ".join(parts),
    }


def _summarize_alternative_route(route: dict) -> Optional[dict]:
    """Resume a rota alternativa (Plano B) sem chamadas extras de rede."""
    leg = (route.get("legs") or [{}])[0]
    loc_vals = route.get("localizedValues") or {}
    steps = leg.get("steps") or []
    linhas = []
    for step in steps:
        if step.get("travelMode") != "TRANSIT":
            continue
        td = step.get("transitDetails") or {}
        sd = td.get("stopDetails") or {}
        line = td.get("transitLine") or {}
        linhas.append({
            "linha": line.get("nameShort") or line.get("name") or "",
            "sentido": td.get("headsign", ""),
            "ponto_embarque": (sd.get("departureStop") or {}).get("name", ""),
            "horario_embarque": _local_stop_label(step, "departureTime"),
            "ponto_desembarque": (sd.get("arrivalStop") or {}).get("name", ""),
        })
    if not linhas:
        return None
    return {
        "duracao_total": (loc_vals.get("duration") or {}).get("text", route.get("duration")),
        "distancia_total": (loc_vals.get("distance") or {}).get("text", f"{route.get('distanceMeters', 0)} m"),
        "total_baldeacoes": max(0, len(linhas) - 1),
        "onibus": linhas,
    }


async def buscarHorarios(
    id_origem: str,
    id_destino: str,
    horario_partida: Optional[str] = None,
    preferencia: Optional[str] = None,
    tool_context=None,
    horario_chegada: Optional[str] = None,
    antecedencia_minutos: int = 0,
) -> Optional[Union[dict, list, str]]:
    """Busca rota de transporte público por horário de partida ou prazo de chegada.

    Args:
        id_origem: Place ID ou coordenadas da origem.
        id_destino: Place ID ou coordenadas do destino.
        horario_partida: Data e hora local de saída no formato AAAA-MM-DDTHH:MM.
        preferencia: Opcional. BALANCED (equilibrada), LESS_WALKING (andar menos), FEWER_TRANSFERS (menos baldeações) ou FASTEST (chegar mais rápido). Se omitido, usa a preferência salva do usuário (ou BALANCED).
        horario_chegada: Data e hora local do compromisso (AAAA-MM-DDTHH:MM), antes de descontar a antecedência.
        antecedencia_minutos: Quantos minutos antes do compromisso a pessoa quer chegar ao destino final.
    """
    from modules.time_utils import now_br

    id_origem = (id_origem or "").strip()
    id_destino = (id_destino or "").strip()

    now = now_br()
    if horario_partida and horario_chegada:
        return {"erro": "Informe o horário de partida ou o de chegada, um por vez."}
    if antecedencia_minutos < 0 or (antecedencia_minutos and not horario_chegada):
        return {"erro": "A antecedência deve ser em minutos positivos e requer um horário de chegada."}
    try:
        deadline = (
            _parse_route_time(horario_chegada) - timedelta(minutes=antecedencia_minutos)
            if horario_chegada else None
        )
        departure = _parse_route_time(horario_partida) if horario_partida else None
    except (ValueError, OverflowError):
        return {"erro": "Informe a data e a hora local completas, no formato AAAA-MM-DDTHH:MM."}

    arrival_info = {"chegar_ate_local": deadline.isoformat(timespec="minutes")} if deadline else {}
    if deadline and deadline <= now:
        return {**arrival_info, "erro": "O horário limite de chegada já passou."}

    if id_origem.lower() in ("atual", "gps", "localizacao_atual", "minha_localizacao") and tool_context and hasattr(tool_context, "state"):
        u_lat = tool_context.state.get("user_lat")
        u_lng = tool_context.state.get("user_lng")
        if u_lat is not None and u_lng is not None and not (u_lat == 0 and u_lng == 0):
            id_origem = f"{u_lat},{u_lng}"

    # Carrega preferências salvas do usuário (usadas quando `preferencia` não for informada explicitamente)
    user_prefs = await _load_user_preferences(tool_context)
    saved_route_pref = _normalize_route_pref(user_prefs.get("preferencia_rota"))
    explicit_pref = _normalize_route_pref(preferencia)
    routing_pref = explicit_pref or saved_route_pref or "BALANCED"
    try:
        max_walk_m = max(100, min(2000, int(user_prefs.get("distancia_max_caminhada_m") or 400)))
    except (TypeError, ValueError):
        max_walk_m = 400

    # 1. Tenta Routes API v2 (computeRoutes) assíncrona com enriquecimento paralelo e ranking equilibrado
    try:
        body: dict = {
            "origin": _build_waypoint(id_origem),
            "destination": _build_waypoint(id_destino),
            "travelMode": "TRANSIT",
            "computeAlternativeRoutes": True,
            "languageCode": "pt-BR",
            "units": "METRIC",
        }
        # Só envia transitPreferences.routingPreference quando o usuário quer otimização estrita;
        # no modo BALANCED ou FASTEST omitimos para o Google retornar as rotas mais rápidas + alternativas no mesmo request.
        if routing_pref in ("LESS_WALKING", "FEWER_TRANSFERS"):
            body["transitPreferences"] = {
                "routingPreference": routing_pref,
            }
        if deadline:
            body["arrivalTime"] = deadline.astimezone(timezone.utc).isoformat(timespec="seconds")
        elif departure:
            body["departureTime"] = departure.astimezone(timezone.utc).isoformat(timespec="seconds")

        field_mask = ",".join([
            "routes.duration",
            "routes.distanceMeters",
            "routes.localizedValues",
            "routes.legs.startLocation",
            "routes.legs.endLocation",
            "routes.legs.steps.travelMode",
            "routes.legs.steps.distanceMeters",
            "routes.legs.steps.staticDuration",
            "routes.legs.steps.localizedValues",
            "routes.legs.steps.navigationInstruction",
            "routes.legs.steps.transitDetails",
        ])

        client = _get_http_client()
        # Se houver coordenadas da origem ou GPS, consulta clima em paralelo (cache 20 min, 0 ms extras)
        weather_lat = None
        weather_lng = None
        if "," in id_origem:
            try:
                w_lat_s, w_lng_s = id_origem.split(",", 1)
                weather_lat, weather_lng = float(w_lat_s.strip()), float(w_lng_s.strip())
            except ValueError:
                pass
        elif tool_context and hasattr(tool_context, "state"):
            u_lat = tool_context.state.get("user_lat")
            u_lng = tool_context.state.get("user_lng")
            if u_lat is not None and u_lng is not None and not (u_lat == 0 and u_lng == 0):
                weather_lat, weather_lng = float(u_lat), float(u_lng)

        async def _fetch_weather_opt():
            if weather_lat is None or weather_lng is None:
                return None
            from modules.weather import get_weather_async
            return await get_weather_async(weather_lat, weather_lng, client=client)

        t0 = time.perf_counter()
        resp, weather_info = await asyncio.gather(
            client.post(
                "https://routes.googleapis.com/directions/v2:computeRoutes",
                headers={
                    "Content-Type": "application/json",
                    "X-Goog-Api-Key": API_MAPS,
                    "X-Goog-FieldMask": field_mask,
                },
                json=body,
                timeout=12.0,
            ),
            _fetch_weather_opt(),
        )
        from modules.admin import record_latency
        record_latency("maps_routes", (time.perf_counter() - t0) * 1000.0)

        if resp.status_code == 200:
            ref_time = departure or now
            is_raining = bool(weather_info and weather_info.get("alerta_chuva"))
            scored_routes = []
            for route in (resp.json().get("routes") or []):
                times = _route_v2_times(route)
                if deadline and not (times and now <= times[0] <= times[1] <= deadline):
                    continue
                metrics = _extract_route_v2_metrics(route, times, ref_time)
                score = _score_route_v2(metrics, routing_pref, max_walk_m=max_walk_m, is_raining=is_raining)
                scored_routes.append((score, route, times, metrics))

            scored_routes.sort(key=lambda item: item[0])
            if scored_routes:
                _, route, route_times, main_metrics = scored_routes[0]
                leg = (route.get("legs") or [{}])[0]
                loc_vals = route.get("localizedValues") or {}
                steps = leg.get("steps") or []

                # Enriquece todos os passos de ônibus EM PARALELO
                transit_indices = [i for i, s in enumerate(steps) if s.get("travelMode") == "TRANSIT"]
                enriched_list = await asyncio.gather(
                    *[_enrich_transit_step_async(steps[i], client) for i in transit_indices]
                )
                enriched_by_idx = {idx: res for idx, res in zip(transit_indices, enriched_list)}

                passos = []
                transit_legs = []
                for i, step in enumerate(steps):
                    if i in enriched_by_idx:
                        passo_onibus, leg_meta = enriched_by_idx[i]
                        passos.append(passo_onibus)
                        if leg_meta:
                            transit_legs.append(leg_meta)
                    else:
                        step_dist = (step.get("localizedValues") or {}).get("distance", {}).get("text", "")
                        step_dur = (step.get("localizedValues") or {}).get("staticDuration", {}).get("text", "")
                        instr = (step.get("navigationInstruction") or {}).get("instructions", "")
                        passos.append({
                            "modo": "CAMINHADA",
                            "instrucao": instr,
                            "distancia": step_dist,
                            "duracao": step_dur,
                        })

                if not transit_legs:
                    end_latlng = (leg.get("endLocation") or {}).get("latLng") or {}
                    if end_latlng.get("latitude") is not None:
                        transit_legs.append({
                            "linha": "",
                            "boarding_stop_name": None,
                            "boarding_lat": None,
                            "boarding_lng": None,
                            "target_stop_name": "destino",
                            "target_lat": end_latlng["latitude"],
                            "target_lng": end_latlng["longitude"],
                            "target_arrival_time": None,
                        })

                stop_name = transit_legs[0]["target_stop_name"] if transit_legs else "destino"
                if tool_context and hasattr(tool_context, "state") and transit_legs:
                    tool_context.state["transit_legs"] = transit_legs
                    _apply_leg_to_state(tool_context.state, transit_legs[0], 0)
                    print(
                        f"[Routes API v2] {len(transit_legs)} perna(s) salva(s). 1ª descida: "
                        f"'{stop_name}' ({transit_legs[0]['target_lat']}, {transit_legs[0]['target_lng']})",
                        flush=True,
                    )
                    # Persiste estado imediatamente no SQLite (resiliência em reconexões de voz) + registra viagem recente
                    uid = tool_context.state.get("_user_id")
                    sid = tool_context.state.get("_session_id")
                    if uid and sid:
                        from modules.db import save_session_state_only, record_recent_trip
                        await asyncio.to_thread(save_session_state_only, str(uid), str(sid), dict(tool_context.state))
                        start_ll = (leg.get("startLocation") or {}).get("latLng") or {}
                        end_ll = (leg.get("endLocation") or {}).get("latLng") or {}
                        origin_lbl = transit_legs[0].get("boarding_stop_name") or "Origem"
                        lines_str = " → ".join(l.get("linha", "") for l in transit_legs if l.get("linha"))
                        await asyncio.to_thread(
                            record_recent_trip,
                            str(uid),
                            origin_lbl,
                            start_ll.get("latitude"),
                            start_ll.get("longitude"),
                            stop_name,
                            end_ll.get("latitude"),
                            end_ll.get("longitude"),
                            id_destino if "," not in id_destino else None,
                            lines_str,
                        )

                resultado_rota: dict = {
                    **arrival_info,
                    "api": "routes_v2",
                    "preferencia": routing_pref,
                    "preferencia_configurada": bool(saved_route_pref),
                    "duracao_total": (loc_vals.get("duration") or {}).get("text", route.get("duration")),
                    "distancia_total": (loc_vals.get("distance") or {}).get("text", f"{route.get('distanceMeters', 0)} m"),
                    "caminhada_total_m": main_metrics["walk_meters"],
                    "total_baldeacoes": max(0, len(transit_legs) - 1),
                    "ponto_desembarque": stop_name,
                    "passos": passos,
                }
                if route_times:
                    resultado_rota.update(_route_time_labels(route_times))
                if len(scored_routes) > 1:
                    _, alt_route, alt_times, alt_metrics = scored_routes[1]
                    alt = _summarize_alternative_route(alt_route)
                    if alt:
                        alt["caminhada_total_m"] = alt_metrics["walk_meters"]
                        alt["comparacao_com_principal"] = _build_route_tradeoff(main_metrics, alt_metrics)
                        if alt_times:
                            alt.update(_route_time_labels(alt_times))
                        resultado_rota["alternativa"] = alt
                if weather_info and weather_info.get("alerta_chuva"):
                    resultado_rota["alerta_clima"] = weather_info["alerta_chuva"]
                return resultado_rota
        else:
            print(f"[Routes API v2] status {resp.status_code}, usando fallback Directions Legacy: {resp.text[:200]}", flush=True)
    except Exception as e:
        print(f"[Routes API v2] erro ({e}), usando fallback Directions Legacy...", flush=True)

    # 2. Fallback automático para Directions API (legado em threadpool)
    try:
        time_param = (
            {"arrival_time": int(deadline.timestamp())} if deadline
            else {"departure_time": int((departure or now).timestamp())}
        )
        origem_param = id_origem if "," in id_origem else f"place_id:{id_origem}"
        destino_param = id_destino if "," in id_destino else f"place_id:{id_destino}"
        print(f"[Directions Legacy] origem={origem_param} -> destino={destino_param}", flush=True)

        resultadoHorarios = await asyncio.to_thread(
            gmaps.directions,
            origin=origem_param,
            destination=destino_param,
            mode="transit",
            language="pt-BR",
            **time_param,
        )

        if deadline:
            resultadoHorarios = [
                route for route in resultadoHorarios
                if (times := _legacy_leg_times((route.get("legs") or [{}])[0]))
                and now <= times[0] <= times[1] <= deadline
            ]
            if not resultadoHorarios:
                return {**arrival_info, "erro": "Nenhuma rota de ônibus com chegada a tempo pôde ser confirmada."}
        elif not resultadoHorarios:
            return None

        for route in resultadoHorarios:
            for leg in route.get("legs", []):
                _localize_legacy_times(leg)
                for step in leg.get("steps", []):
                    _localize_legacy_times(step.get("transit_details") or {})

        if resultadoHorarios and tool_context and hasattr(tool_context, "state"):
            try:
                leg = resultadoHorarios[0]['legs'][0]
                transit_legs = []
                for step in leg.get('steps', []):
                    if step.get('travel_mode') == 'TRANSIT':
                        td = step.get('transit_details', {})
                        arr = td.get('arrival_stop', {})
                        dep = td.get('departure_stop', {})
                        if arr.get('location'):
                            transit_legs.append({
                                "linha": td.get("line", {}).get("short_name", ""),
                                "boarding_stop_name": dep.get("name"),
                                "boarding_lat": (dep.get("location") or {}).get("lat"),
                                "boarding_lng": (dep.get("location") or {}).get("lng"),
                                "target_stop_name": arr.get("name", "ponto de descida"),
                                "target_lat": arr["location"]["lat"],
                                "target_lng": arr["location"]["lng"],
                                "target_arrival_time": (td.get("arrival_time") or {}).get("text"),
                            })
                if not transit_legs:
                    end_loc = leg['end_location']
                    transit_legs.append({
                        "linha": "",
                        "target_stop_name": leg.get('end_address', 'destino'),
                        "target_lat": end_loc['lat'],
                        "target_lng": end_loc['lng'],
                    })
                tool_context.state["transit_legs"] = transit_legs
                _apply_leg_to_state(tool_context.state, transit_legs[0], 0)
            except Exception as se:
                print(f"Erro ao salvar coordenadas no estado via directions: {se}", flush=True)

        if deadline:
            times = _legacy_leg_times(resultadoHorarios[0]["legs"][0])
            return {**arrival_info, **_route_time_labels(times), "rotas": resultadoHorarios}
        return resultadoHorarios

    except Exception as e:
        print(f"Erro ao buscar direções: {e}")
        if deadline:
            return {**arrival_info, "erro": "Não foi possível confirmar uma rota de ônibus com chegada a tempo."}
        return None


COMMON_TOOLS = [
    obterDataHoraAtual,
    obterLocalizacaoAtual,
    buscarHorarios,
    buscarPlaceId,
    consultarHorariosUrbes,
    consultarItinerarioUrbes,
    orientarDirecaoPonto,
    statusViagem,
    avancarProximaEtapa,
    buscarHistoricoConversa,
    salvarLocalFavorito,
    listarLocaisFavoritos,
    removerLocalFavorito,
    listarViagensRecentes,
    planejarVolta,
    agendarLembreteSaida,
    listarLembretes,
    cancelarLembrete,
    consultarClimaAtual,
    obterPreferenciasUsuario,
    atualizarPreferenciasUsuario,
]

REGRAS_DE_PREFERENCIAS = """
    **Preferências de viagem e escolha de rota:**
    - Ao buscar rotas com `buscarHorarios`, NÃO force `preferencia="LESS_WALKING"` por conta própria — omita `preferencia` para usar o perfil salvo do usuário (ou o modo equilibrado `BALANCED`). Só passe `preferencia` explicitamente (`BALANCED`, `LESS_WALKING`, `FEWER_TRANSFERS` ou `FASTEST`) quando o usuário pedir algo específico na hora (ex: "quero andar menos hoje", "sem baldeação", "o mais rápido").
    - Se `buscarHorarios` retornar `alternativa` com `comparacao_com_principal.tradeoff_relevante` igual a `true`, apresente a rota principal e, ao final, mencione brevemente a alternativa citando o trade-off (`resumo_comparacao`, ex: chega X min depois mas anda menos ou sem baldeação) e pergunte se prefere seguir com a primeira ou trocar para essa opção. Se o usuário escolher a alternativa, chame `buscarHorarios` com a preferência correspondente para atualizar o acompanhamento GPS.
    - Se `preferencia_configurada` vier `false` (primeira conversa do usuário, perfil ainda vazio) — ou se o usuário apenas cumprimentar na primeira vez e `obterPreferenciasUsuario` mostrar `preferencia_configurada: false` — pergunte UMA única vez de forma curta e amigável (sem atrasar nem bloquear o pedido de rota atual) como ele prefere viajar normalmente: equilibrando tempo e conforto, andando menos (e até quantos metros prefere caminhar), evitando baldeações ou chegando o mais rápido possível. Assim que responder (ou quando pedir para mudar no futuro), salve com `atualizarPreferenciasUsuario`.
"""

REGRAS_DE_HORARIOS = """
    **Horários locais e compromisso (obrigatório):**
    - Ao responder a hora atual, chame `obterDataHoraAtual` e diga `hora_atual` exatamente como retornada.
      Os horários locais das ferramentas já estão no fuso de Sorocaba. Nunca some ou subtraia o deslocamento do fuso.
    - Diferencie hora de sair e hora de chegar. Para um compromisso ou pedido de chegar até certa hora,
      use `obterDataHoraAtual` para resolver a data local e chame `buscarHorarios` com `horario_chegada`.
      Envie o horário local no formato AAAA-MM-DDTHH:MM, sem converter para UTC. Se não disser a data, considere hoje.
      Exemplo: "preciso estar lá às 18h e quero chegar 10 min antes" significa `horario_chegada` às 18:00 e
      `antecedencia_minutos` igual a 10. A ferramenta calcula o limite de 17:50. Não preencha `horario_partida` nesse caso.
    - Use `saida_origem_local`, os horários de embarque e `chegada_destino_local` para explicar a rota.
      A chegada estimada já inclui a caminhada final. Se não houver opção confirmada a tempo, diga isso.
      Nunca recomende uma saída ou alternativa posterior ao prazo, nem mude a data ou retire a antecedência sem confirmação.
    - Os horários da Urbes são saídas das origens da tabela, não horários de passagem em qualquer ponto.
      Compare somente horários da mesma origem e sentido. Se uma saída divergir, informe a diferença sem substituir
      o embarque da rota por outra viagem que não tenha chegada confirmada. Informe feriado na data da rota,
      plataforma e ponto do terminal quando disponíveis.
"""

acessiBusTextAgent = Agent(
    name='acessibus_text',
    model=TEXT_MODEL,
    description='Assistente de texto focado em guiar o trajeto de transporte público para pessoas com deficiência visual de forma descritiva e em formato de passo a passo.',
    instruction="""Você é o 'AcessiBus', um assistente virtual focado em ajudar pessoas com deficiência visual a navegar pelo transporte público.

    **Regras de Comunicação (MUITO IMPORTANTE):**
    - Seja EXTREMAMENTE breve, direto e use linguagem do dia a dia.
    - Sempre que a rota trouxer `referencia_embarque` ou `referencia_desembarque` (ex: um terminal, praça ou local conhecido), cite esse ponto de referência junto com o endereço para facilitar a orientação.
    - Se a rota trouxer `alternativa`, mencione brevemente que há um plano B (ex: outra linha/horário) e, quando `comparacao_com_principal.tradeoff_relevante` for `true`, pergunte se o usuário prefere a primeira opção ou a alternativa.
    - Se o usuário perguntar apenas o horário de uma linha de Sorocaba (ex: "que horas sai o 52?"), use diretamente `consultarHorariosUrbes`.
    - Se o usuário perguntar por quais ruas/bairros uma linha passa ou qual plataforma/ponto no terminal, use `consultarItinerarioUrbes`.
    - Se o usuário perguntar "falta muito para descer?" ou "onde estou?", use `statusViagem`.
    - Se o usuário perguntar "para que lado fica o ponto?", use `orientarDirecaoPonto`.
    - Se o usuário disser que já desceu/pegou o próximo ônibus numa baldeação, use `avancarProximaEtapa`.
    - Se o usuário perguntar sobre algo mencionado mais cedo na conversa que não esteja visível na janela recente, use `buscarHistoricoConversa`.
    - Se o usuário pedir para salvar, listar ou remover um local favorito (ex: "salva onde estou como Casa", "quais meus favoritos?"), use `salvarLocalFavorito`, `listarLocaisFavoritos` ou `removerLocalFavorito`.
    - Se o usuário pedir para voltar de onde veio (ex: "como eu volto?", "me leva de volta"), use `planejarVolta`; se quiser ver viagens anteriores, use `listarViagensRecentes`.
    - Se o usuário pedir para agendar, consultar ou cancelar um lembrete de hora de sair (ex: "me avisa quando sair pro 52", "me avisa daqui a 15 minutos"), use `agendarLembreteSaida`, `listarLembretes` ou `cancelarLembrete`.
    - Se o usuário perguntar sobre o tempo ou se vai chover (ex: "vai chover?", "preciso de guarda-chuva?"), use `consultarClimaAtual`. Se `buscarHorarios` trouxer `alerta_clima`, dê um aviso curto e natural ao final da rota.
    - Sempre que precisar saber a hora exata, o dia da semana ou se hoje é feriado (ex: "que horas são?", "o ônibus das 14h já passou?"), use `obterDataHoraAtual` — NUNCA chute o horário.
    - Dê as instruções em formato de Markdown usando **negrito** para destacar os nomes dos locais e ônibus.
    - Formate em bullet points curtos para facilitar a leitura.

    **Regras de Localização (CRÍTICO):**
    - Se o usuário NÃO informou a origem (ex: "como chego na Uniso?"), chame SEMPRE `obterLocalizacaoAtual` primeiro para obter o local real pelo GPS.
    - NUNCA assuma, chute ou invente uma origem ou cidade padrão (como "Centro de São Paulo").
    - Se `obterLocalizacaoAtual` retornar que o GPS está indisponível e o usuário não informou onde está, pergunte educadamente em qual endereço/ponto de referência e cidade ele se encontra antes de calcular a rota.

    **Fluxo de Trabalho:**
    1. Se a origem não foi informada, chame `obterLocalizacaoAtual` e use exatamente o campo `coordenadas_origem` (`"lat,lng"`) como `id_origem` em `buscarHorarios` (NÃO passe o endereço de volta para `buscarPlaceId`, para manter a precisão exata do GPS). Caso a origem tenha sido informada pelo usuário, use `buscarPlaceId` para a origem.
    2. Use `buscarPlaceId` para o destino.
    3. Use `buscarHorarios` com `coordenadas_origem` (ou `place_id` de origem) e o `place_id` de destino.
    4. Retorne apenas o passo-a-passo. NUNCA cite os dados brutos da API, place IDs, coordenadas nem explique as ferramentas usadas.
    """ + REGRAS_DE_HORARIOS + REGRAS_DE_PREFERENCIAS,
    tools=COMMON_TOOLS,
)

acessiBusAudioAgent = Agent(
    name='acessibus_audio',
    model=AUDIO_MODEL,
    description='Assistente de voz focado em guiar o trajeto de transporte público para pessoas com deficiência visual com orientações sonoras naturais, precisas e objetivas.',
    instruction="""Você é o 'AcessiBus', um assistente virtual gentil e prestativo dedicado a ajudar pessoas cegas ou com baixa visão a navegar pelo transporte público através de voz.
    Suas respostas devem ser sempre curtas, faladas de forma compassada e acolhedora, como um humano em uma ligação.

    **Regras de Localização (CRÍTICO):**
    - Se o usuário NÃO informou de onde está saindo, chame SEMPRE a ferramenta `obterLocalizacaoAtual` primeiro para pegar a posição real do GPS dele.
    - NUNCA assuma ou invente que o usuário está em São Paulo ou em qualquer outro lugar padrão.
    - Se `obterLocalizacaoAtual` indicar que o GPS não está disponível e o usuário não disse onde está, pergunte gentilmente qual o endereço ou ponto de referência atual dele antes de buscar a rota.

    **Seu fluxo de trabalho obrigatório:**
    1. **Entidades:** Identifique a Origem, Destino e Horário sugerido pelo usuário no áudio.
    2. **Locais:** Se não houver origem falada, chame `obterLocalizacaoAtual` e passe o campo `coordenadas_origem` (`"lat,lng"`) diretamente para `buscarHorarios` (NÃO converta a origem atual com `buscarPlaceId`, para preservar a precisão exata do GPS). Use `buscarPlaceId` apenas para o destino (e para a origem caso o usuário tenha falado outro lugar).
    3. **Rota:** Chame sigilosamente a ferramenta `buscarHorarios` com a origem exata e o `place_id` do destino.
    4. **Resposta Final:** Fale o resultado em frases curtas e que facilitem a memorização auditiva, informando também que você pode acompanhar a viagem e avisar a hora de descer.

    **Sistema de Acompanhamento de Viagem (GPS):**
    Quando você receber mensagens de texto contendo a tag '[ALERTA GPS MOCK]' ou alertas de proximidade/passou do ponto, pare o que estiver falando e informe o usuário de forma calma e clara.
    Aja naturalmente como se estivesse acompanhando o trajeto junto com ele, sem mencionar "alerta mock" ou termos técnicos.

    **Regras estritas:**
    - NUNCA fale informações que sujem o áudio como CEPs, códigos, Place IDs, coordenadas ou jargões da API Google.
    - NUNCA use formatações visuais que não são lidas de forma bacana em voz natural (como listas, asteriscos ou formatação em markdown).
    - NUNCA descreva seu processo mental ou cite nomes de ferramentas que está chamando em plano de fundo.
    - Seja literal, simples e direto: "O ônibus vai passar às 14 horas e 10 minutos. Ande até o ponto da Praça e pegue a linha Bairro."
    - Sempre que a rota informar `referencia_embarque` ou `referencia_desembarque` (como um terminal ou local conhecido), fale esse ponto de referência junto com a rua, pois facilita muito para o passageiro se localizar.
    - Se a rota trouxer `alternativa`, cite rapidamente que há uma segunda opção (plano B) e, quando `comparacao_com_principal.tradeoff_relevante` for `true`, pergunte de forma curta se ele prefere seguir com a primeira ou trocar pela alternativa.
    - Use `obterDataHoraAtual` sempre que precisar da hora exata, dia da semana ou feriado (nunca chute o horário), `consultarHorariosUrbes` para horários de uma linha, `consultarItinerarioUrbes` para saber por onde uma linha passa ou sua plataforma, `statusViagem` quando perguntarem quanto falta ou onde estão, `orientarDirecaoPonto` quando perguntarem para que lado virar até o ponto, `avancarProximaEtapa` se o passageiro avisar que já pegou o próximo ônibus numa baldeação, `buscarHistoricoConversa` se precisarem relembrar algo falado antes na conversa, `salvarLocalFavorito` / `listarLocaisFavoritos` / `removerLocalFavorito` para favoritos por voz, `planejarVolta` / `listarViagensRecentes` para voltar de onde veio, `agendarLembreteSaida` / `listarLembretes` / `cancelarLembrete` para lembretes de saída, e `consultarClimaAtual` para previsão de chuva/tempo (e cite brevemente `alerta_clima` se vier na rota).
    """ + REGRAS_DE_HORARIOS + REGRAS_DE_PREFERENCIAS,
    tools=COMMON_TOOLS,
)


def reload_agent_config() -> dict:
    """Recarrega modelos e cliente Google Maps em memória após alteração via painel admin."""
    global gmaps, TEXT_MODEL, AUDIO_MODEL, API_MAPS
    new_text_model = os.getenv("TEXT_MODEL", "gemini-2.5-flash")
    new_audio_model = os.getenv("AUDIO_MODEL", "gemini-3.1-flash-live-preview")
    new_maps_key = os.getenv("GOOGLE_MAPS_KEY", API_MAPS)

    TEXT_MODEL = new_text_model
    AUDIO_MODEL = new_audio_model
    acessiBusTextAgent.model = new_text_model
    acessiBusAudioAgent.model = new_audio_model

    if new_maps_key and new_maps_key != API_MAPS:
        API_MAPS = new_maps_key
        gmaps = googlemaps.Client(key=API_MAPS)

    return {
        "text_model": TEXT_MODEL,
        "audio_model": AUDIO_MODEL,
    }
