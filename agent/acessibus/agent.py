from google.adk.agents import Agent
import googlemaps
import requests
from typing import Optional, Union
from datetime import datetime, timezone
from dotenv import load_dotenv, find_dotenv
import math
import os
import time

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

def _haversine_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6371000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _buscar_referencia_proxima(
    lat: float,
    lng: float,
    raio_geral: float = 60.0,
    raio_terminal: float = 150.0,
    nome_atual: str = "",
) -> Optional[str]:
    """Usa Places API (New) searchNearby com cache geográfico (~11m, 24h) e raio restrito (60m geral / 150m terminais)."""
    from modules.maps_cache import get_cached_nearby, set_cached_nearby

    hit, cached_val = get_cached_nearby(float(lat), float(lng), raio_geral, raio_terminal)
    if hit:
        return cached_val

    try:
        max_radius = max(float(raio_geral), float(raio_terminal))
        resp = requests.post(
            "https://places.googleapis.com/v1/places:searchNearby",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": API_MAPS,
                "X-Goog-FieldMask": "places.displayName,places.primaryType,places.types,places.location",
            },
            json={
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
            },
            timeout=6,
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

        # 1. Prioriza terminais/estações de transporte dentro de `raio_terminal`
        for p in places:
            p_types = set(p.get("types") or [])
            if p.get("primaryType") in transit_types or (p_types & transit_types):
                name = (p.get("displayName") or {}).get("text", "")
                if is_valid_name(name) and dist_m(p) <= raio_terminal:
                    set_cached_nearby(float(lat), float(lng), raio_geral, raio_terminal, name)
                    return name

        # 2. Demais marcos conhecidos somente se estiverem dentro de `raio_geral`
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


def obterLocalizacaoAtual(tool_context=None) -> dict:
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

    try:
        from modules.maps_cache import get_cached_revgeo, set_cached_revgeo

        endereco = get_cached_revgeo(float(lat), float(lng))
        if not endereco:
            resultado = gmaps.reverse_geocode(
                (lat, lng),
                language="pt-BR",
                result_type=["street_address", "premise", "route"],
            )
            if not resultado:
                resultado = gmaps.reverse_geocode((lat, lng), language="pt-BR")

            endereco = resultado[0].get("formatted_address", f"{lat},{lng}") if resultado else f"{lat},{lng}"
            set_cached_revgeo(float(lat), float(lng), endereco)
        referencia = _buscar_referencia_proxima(lat, lng, raio_geral=50.0, raio_terminal=50.0, nome_atual=endereco)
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
    except Exception as e:
        print(f"Erro no reverse_geocode: {e}", flush=True)
        return {
            "disponivel": True,
            "coordenadas_origem": f"{lat},{lng}",
            "endereco": f"{lat},{lng}",
        }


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


def buscarPlaceId(endereco: str, tool_context=None) -> Optional[str]:
    print(f"Buscando place id para: {endereco}", flush=True)
    user_lat = None
    user_lng = None
    if tool_context and hasattr(tool_context, "state"):
        u_lat = tool_context.state.get("user_lat")
        u_lng = tool_context.state.get("user_lng")
        if u_lat is not None and u_lng is not None and not (u_lat == 0 and u_lng == 0):
            user_lat = float(u_lat)
            user_lng = float(u_lng)

    from modules.maps_cache import get_cached_place_id, set_cached_place_id

    cached_pid = get_cached_place_id(endereco, user_lat, user_lng)
    if cached_pid:
        print(f"[MapsCache] Place ID em cache para '{endereco}' -> {cached_pid}", flush=True)
        return cached_pid

    # 1. Tenta Places API (New) — mais precisa para pontos de interesse e nomes populares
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

        resp = requests.post(
            "https://places.googleapis.com/v1/places:searchText",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": API_MAPS,
                "X-Goog-FieldMask": "places.id,places.displayName,places.formattedAddress",
            },
            json=payload,
            timeout=10,
        )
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

    # 2. Fallback automático para Geocoding API (legado)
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

        resultadoGeocode = gmaps.geocode(endereco, **geocode_kwargs)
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


def _compute_route_distance_eta(
    lat1: float, lng1: float, lat2: float, lng2: float, travel_mode: str = "DRIVE"
) -> Optional[dict]:
    """Calcula distância real pelo trajeto das ruas e tempo estimado (com trânsito ao vivo em DRIVE) via Routes API v2."""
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

        resp = requests.post(
            "https://routes.googleapis.com/directions/v2:computeRoutes",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": API_MAPS,
                "X-Goog-FieldMask": "routes.distanceMeters,routes.duration,routes.localizedValues",
            },
            json=body,
            timeout=8,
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


def consultarItinerarioUrbes(linha: str, filtro_rua: Optional[str] = None) -> dict:
    """Consulta terminal, plataforma, ponto de embarque e ruas do itinerário oficial da Urbes (Sorocaba)."""
    from modules.urbes import get_urbes_itinerary
    info = get_urbes_itinerary(linha)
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


def orientarDirecaoPonto(tool_context=None) -> dict:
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
    walk_info = _compute_route_distance_eta(float(u_lat), float(u_lng), float(dest_lat), float(dest_lng), travel_mode="WALK")

    now = time.time()
    mov_bearing = st.get("movement_bearing")
    mov_ts = float(st.get("movement_ts") or 0)
    compass = st.get("user_heading")

    # Prioriza trajetória real se o usuário se deslocou nos últimos 45s (imune a interferência magnética)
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


def statusViagem(tool_context=None) -> dict:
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

    from modules.maps_cache import (
        get_cached_revgeo,
        set_cached_revgeo,
        record_route_status_hit,
        record_route_status_miss,
    )

    endereco_atual = get_cached_revgeo(float(u_lat), float(u_lng))
    if not endereco_atual:
        try:
            rev = gmaps.reverse_geocode((u_lat, u_lng), language="pt-BR", result_type=["street_address", "route"])
            if not rev:
                rev = gmaps.reverse_geocode((u_lat, u_lng), language="pt-BR")
            if rev:
                endereco_atual = rev[0].get("formatted_address")
                if endereco_atual:
                    set_cached_revgeo(float(u_lat), float(u_lng), endereco_atual)
        except Exception:
            pass

    if t_lat is None or t_lng is None:
        return {
            "disponivel": True,
            "viagem_ativa": False,
            "local_atual": endereco_atual or f"{u_lat},{u_lng}",
            "mensagem": "Nenhum destino de viagem definido ainda.",
        }

    # Cache curto por sessão: reaproveita se deslocou < 100m e < 45s para o mesmo destino
    now_ts = time.time()
    last_sr = st.get("_last_status_route")
    route_info = None
    if (
        isinstance(last_sr, dict)
        and last_sr.get("target_lat") == t_lat
        and last_sr.get("target_lng") == t_lng
        and (now_ts - float(last_sr.get("ts", 0))) < 45.0
        and _haversine_m(float(u_lat), float(u_lng), float(last_sr["lat"]), float(last_sr["lng"])) < 100.0
    ):
        route_info = last_sr.get("route_info")
        record_route_status_hit()
    else:
        record_route_status_miss()
        route_info = _compute_route_distance_eta(float(u_lat), float(u_lng), float(t_lat), float(t_lng), travel_mode="DRIVE")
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

    # Estima tempo de ônibus considerando paradas intermediárias (~1.3x sobre trânsito real quando > 500m)
    tempo_onibus = None
    if route_info and route_info.get("duracao_segundos") is not None:
        fator = 1.3 if dist_m > 500 else 1.0
        mins = max(1, int(round((route_info["duracao_segundos"] * fator) / 60.0)))
        tempo_onibus = f"cerca de {mins} minuto" if mins == 1 else f"cerca de {mins} minutos"

    resp_status = {
        "disponivel": True,
        "viagem_ativa": True,
        "local_atual": endereco_atual or f"{u_lat},{u_lng}",
        "ponto_descida": t_nome,
        "distancia_trajeto": route_info["distancia_texto"] if route_info and route_info.get("distancia_texto") else f"{dist_reta} metros",
        "distancia_metros_trajeto": dist_m,
        "tempo_estimado_onibus": tempo_onibus or (route_info["tempo_estimado"] if route_info else None),
        "tempo_transito_direto": route_info["tempo_estimado"] if route_info else None,
        "calculo": "trajeto_real_com_transito" if route_info else "linha_reta_fallback",
    }
    if st.get("target_arrival_time"):
        resp_status["horario_previsto_chegada"] = st["target_arrival_time"]
    return resp_status


def consultarHorariosUrbes(linha: str) -> dict:
    """Consulta a tabela oficial de horários da Urbes (Sorocaba) para uma linha específica (com cache de 24h)."""
    from modules.urbes import get_urbes_line_schedule
    res = get_urbes_line_schedule(linha)
    if not res:
        return {
            "encontrada": False,
            "erro": f"Não encontrei a linha '{linha}' na tabela oficial da Urbes (Sorocaba).",
        }
    return {"encontrada": True, **res}


def buscarHorarios(
    id_origem: str,
    id_destino: str,
    horario_partida: Optional[str] = None,
    preferencia: str = "LESS_WALKING",
    tool_context=None,
) -> Optional[Union[dict, list, str]]:
    id_origem = (id_origem or "").strip()
    id_destino = (id_destino or "").strip()

    # Se o modelo passar marcador genérico de origem atual, usa as coordenadas exatas do GPS
    if id_origem.lower() in ("atual", "gps", "localizacao_atual", "minha_localizacao") and tool_context and hasattr(tool_context, "state"):
        u_lat = tool_context.state.get("user_lat")
        u_lng = tool_context.state.get("user_lng")
        if u_lat is not None and u_lng is not None and not (u_lat == 0 and u_lng == 0):
            id_origem = f"{u_lat},{u_lng}"

    # 1. Tenta Routes API v2 (computeRoutes) com LESS_WALKING / FEWER_TRANSFERS e FieldMask compacto
    try:
        routing_pref = "FEWER_TRANSFERS" if (preferencia or "").upper() == "FEWER_TRANSFERS" else "LESS_WALKING"
        body = {
            "origin": _build_waypoint(id_origem),
            "destination": _build_waypoint(id_destino),
            "travelMode": "TRANSIT",
            "computeAlternativeRoutes": False,
            "languageCode": "pt-BR",
            "units": "METRIC",
            "transitPreferences": {
                "routingPreference": routing_pref,
            },
        }
        if horario_partida:
            body["departureTime"] = horario_partida
        else:
            body["departureTime"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        field_mask = ",".join([
            "routes.duration",
            "routes.distanceMeters",
            "routes.localizedValues",
            "routes.legs.startLocation",
            "routes.legs.endLocation",
            "routes.legs.steps.travelMode",
            "routes.legs.steps.distanceMeters",
            "routes.legs.steps.localizedValues",
            "routes.legs.steps.navigationInstruction",
            "routes.legs.steps.transitDetails",
        ])

        resp = requests.post(
            "https://routes.googleapis.com/directions/v2:computeRoutes",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": API_MAPS,
                "X-Goog-FieldMask": field_mask,
            },
            json=body,
            timeout=12,
        )

        if resp.status_code == 200:
            routes = resp.json().get("routes") or []
            if routes:
                route = routes[0]
                leg = (route.get("legs") or [{}])[0]
                loc_vals = route.get("localizedValues") or {}
                end_latlng = (leg.get("endLocation") or {}).get("latLng") or {}
                target_lat = end_latlng.get("latitude")
                target_lng = end_latlng.get("longitude")
                stop_name = "destino"
                target_arrival_time = None
                boarding_lat = None
                boarding_lng = None
                boarding_stop_name = None

                passos = []
                for step in leg.get("steps") or []:
                    mode = step.get("travelMode", "")
                    step_dist = (step.get("localizedValues") or {}).get("distance", {}).get("text", "")
                    step_dur = (step.get("localizedValues") or {}).get("staticDuration", {}).get("text", "")
                    if mode == "TRANSIT":
                        td = step.get("transitDetails") or {}
                        from modules.maps_cache import is_raw_street_address, record_nearby_skipped

                        sd = td.get("stopDetails") or {}
                        dep_stop_obj = sd.get("departureStop") or {}
                        dep_stop = dep_stop_obj.get("name", "")
                        dep_latlng = (dep_stop_obj.get("location") or {}).get("latLng") or {}
                        dep_ref = None
                        if dep_latlng.get("latitude") is not None:
                            if is_raw_street_address(dep_stop):
                                dep_ref = _buscar_referencia_proxima(dep_latlng["latitude"], dep_latlng["longitude"], raio_geral=60.0, raio_terminal=150.0, nome_atual=dep_stop)
                            else:
                                record_nearby_skipped()
                            if boarding_lat is None:
                                boarding_lat = dep_latlng["latitude"]
                                boarding_lng = dep_latlng["longitude"]
                                boarding_stop_name = dep_ref or dep_stop

                        arr_stop_obj = sd.get("arrivalStop") or {}
                        arr_stop = arr_stop_obj.get("name", "")
                        arr_latlng = (arr_stop_obj.get("location") or {}).get("latLng") or {}
                        arr_ref = None
                        if arr_latlng.get("latitude") is not None:
                            if is_raw_street_address(arr_stop):
                                arr_ref = _buscar_referencia_proxima(arr_latlng["latitude"], arr_latlng["longitude"], raio_geral=60.0, raio_terminal=150.0, nome_atual=arr_stop)
                            else:
                                record_nearby_skipped()

                        if arr_latlng.get("latitude") is not None and stop_name == "destino":
                            target_lat = arr_latlng["latitude"]
                            target_lng = arr_latlng["longitude"]
                            stop_name = arr_ref if (arr_ref and arr_stop.lower().startswith(("rua ", "r. ", "av.", "avenida ", "rod."))) else (arr_stop or stop_name)

                        line = td.get("transitLine") or {}
                        line_name = line.get("nameShort") or line.get("name") or ""
                        td_loc = td.get("localizedValues") or {}
                        dep_time = ((td_loc.get("departureTime") or {}).get("time") or {}).get("text", "")
                        arr_time = ((td_loc.get("arrivalTime") or {}).get("time") or {}).get("text", "")
                        if arr_time and target_arrival_time is None:
                            target_arrival_time = arr_time
                        passo_onibus = {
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

                        # Cruza automaticamente com a tabela oficial e plataforma da Urbes (cache)
                        if line_name:
                            from modules.urbes import get_urbes_line_schedule, get_urbes_itinerary
                            urbes_info = get_urbes_line_schedule(line_name)
                            if urbes_info:
                                passo_onibus["horarios_oficiais_urbes"] = {
                                    "tipo_dia": urbes_info["tipo_dia"],
                                    "proximas_saidas": urbes_info["proximas_saidas"],
                                }
                            itin_info = get_urbes_itinerary(line_name)
                            if itin_info:
                                plat = (itin_info.get("plataforma") or "").strip()
                                ponto = (itin_info.get("ponto") or "").strip()
                                if plat and plat != "-":
                                    passo_onibus["plataforma_urbes"] = plat
                                if ponto and ponto != "-":
                                    passo_onibus["ponto_urbes"] = ponto
                        passos.append(passo_onibus)
                    else:
                        instr = (step.get("navigationInstruction") or {}).get("instructions", "")
                        passos.append({
                            "modo": "CAMINHADA",
                            "instrucao": instr,
                            "distancia": step_dist,
                            "duracao": step_dur,
                        })

                if tool_context and hasattr(tool_context, "state") and target_lat is not None and target_lng is not None:
                    tool_context.state["target_lat"] = target_lat
                    tool_context.state["target_lng"] = target_lng
                    tool_context.state["target_stop_name"] = stop_name
                    tool_context.state["alert_stage"] = 0
                    if target_arrival_time:
                        tool_context.state["target_arrival_time"] = target_arrival_time
                    if boarding_lat is not None and boarding_lng is not None:
                        tool_context.state["boarding_lat"] = boarding_lat
                        tool_context.state["boarding_lng"] = boarding_lng
                        tool_context.state["boarding_stop_name"] = boarding_stop_name or "ponto de embarque"
                    print(
                        f"[Routes API v2] Desembarque salvo: '{stop_name}' ({target_lat}, {target_lng})",
                        flush=True,
                    )

                return {
                    "api": "routes_v2",
                    "preferencia": routing_pref,
                    "duracao_total": (loc_vals.get("duration") or {}).get("text", route.get("duration")),
                    "distancia_total": (loc_vals.get("distance") or {}).get("text", f"{route.get('distanceMeters', 0)} m"),
                    "ponto_desembarque": stop_name,
                    "passos": passos,
                }
        else:
            print(f"[Routes API v2] status {resp.status_code}, usando fallback Directions Legacy: {resp.text[:200]}", flush=True)
    except Exception as e:
        print(f"[Routes API v2] erro ({e}), usando fallback Directions Legacy...", flush=True)

    # 2. Fallback automático para Directions API (legado)
    try:
        if not horario_partida:
            horario_partida = datetime.now()

        origem_param = id_origem if "," in id_origem else f"place_id:{id_origem}"
        destino_param = id_destino if "," in id_destino else f"place_id:{id_destino}"
        print(f"[Directions Legacy] origem={origem_param} -> destino={destino_param}", flush=True)

        resultadoHorarios = gmaps.directions(
            origin=origem_param,
            destination=destino_param,
            mode="transit",
            departure_time=horario_partida,
            language="pt-BR",
        )

        if not resultadoHorarios:
            print("Nenhuma rota de transporte público foi encontrada.")
            return None

        if resultadoHorarios and tool_context and hasattr(tool_context, "state"):
            try:
                leg = resultadoHorarios[0]['legs'][0]
                target_loc = leg['end_location']
                stop_name = leg.get('end_address', 'destino')

                for step in leg.get('steps', []):
                    if step.get('travel_mode') == 'TRANSIT':
                        arrival_stop = step.get('transit_details', {}).get('arrival_stop', {})
                        if arrival_stop.get('location'):
                            target_loc = arrival_stop['location']
                            stop_name = arrival_stop.get('name', stop_name)
                            break

                tool_context.state['target_lat'] = target_loc['lat']
                tool_context.state['target_lng'] = target_loc['lng']
                tool_context.state['target_stop_name'] = stop_name
                tool_context.state['alert_stage'] = 0
                print(
                    f"[Directions Legacy] Desembarque salvo: '{stop_name}' "
                    f"({target_loc['lat']}, {target_loc['lng']})",
                    flush=True,
                )
            except Exception as se:
                print(f"Erro ao salvar coordenadas no estado via directions: {se}", flush=True)

        return resultadoHorarios

    except Exception as e:
        print(f"Erro ao buscar direções: {e}")
        return None


acessiBusTextAgent = Agent(
    name='acessibus_text',
    model=TEXT_MODEL,
    description='Assistente de texto focado em guiar o trajeto de transporte público para pessoas com deficiência visual de forma descritiva e em formato de passo a passo.',
    instruction="""Você é o 'AcessiBus', um assistente virtual focado em ajudar pessoas com deficiência visual a navegar pelo transporte público.

    **Regras de Comunicação (MUITO IMPORTANTE):**
    - Seja EXTREMAMENTE breve, direto e use linguagem do dia a dia.
    - Sempre que a rota trouxer `referencia_embarque` ou `referencia_desembarque` (ex: um terminal, praça ou local conhecido), cite esse ponto de referência junto com o endereço para facilitar a orientação.
    - Sempre que a rota trouxer `horarios_oficiais_urbes`, cruze com o horário do Maps; se houver diferença, informe o horário oficial de saída da Urbes para o usuário não perder o ônibus. Se houver `plataforma_urbes` ou `ponto_urbes`, informe também (ex: Plataforma P.1, Ponto C).
    - Se o usuário perguntar apenas o horário de uma linha de Sorocaba (ex: "que horas sai o 52?"), use diretamente `consultarHorariosUrbes`.
    - Se o usuário perguntar por quais ruas/bairros uma linha passa ou qual plataforma/ponto no terminal, use `consultarItinerarioUrbes`.
    - Se o usuário perguntar "falta muito para descer?" ou "onde estou?", use `statusViagem`.
    - Se o usuário perguntar "para que lado fica o ponto?", use `orientarDirecaoPonto`.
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
    """,
    tools=[
        obterLocalizacaoAtual,
        buscarHorarios,
        buscarPlaceId,
        consultarHorariosUrbes,
        consultarItinerarioUrbes,
        orientarDirecaoPonto,
        statusViagem,
    ]
)

acessiBusAudioAgent = Agent(
    name='acessibus_audio',
    # Utilizamos o modelo Live para garantir baixa latência e compatibilidade com o google-adk
    model=AUDIO_MODEL,
    description='Assistente de voz focado em guiar o trajeto de transporte público para pessoas com deficiência visual com orientações sonoras naturais, precisas e objetivas.',
    # O prompt foi adaptado para a experiência de fala: mais direto e sem formatação visual (listas, etc)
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
    Quando você receber mensagens de texto contendo a tag '[ALERTA GPS MOCK]' ou alertas de proximidade, pare o que estiver falando e informe o usuário progressivamente sobre a proximidade do destino. Exemplo: "Ei, atenção! O seu destino está a cerca de 2 minutos de distância. Eu te aviso quando for a hora de descer."
    Aja naturalmente como se estivesse acompanhando o trajeto junto com ele, sem mencionar "alerta mock" ou termos técnicos.

    **Regras estritas:**
    - NUNCA fale informações que sujem o áudio como CEPs, códigos, Place IDs, coordenadas ou jargões da API Google.
    - NUNCA use formatações visuais que não são lidas de forma bacana em voz natural (como listas, asteriscos ou formatação em markdown).
    - NUNCA descreva seu processo mental ou cite nomes de ferramentas que está chamando em plano de fundo.
    - Seja literal, simples e direto: "O ônibus vai passar às 14 horas e 10 minutos. Ande até o ponto da Praça e pegue a linha Bairro."
    - Sempre que a rota informar `referencia_embarque` ou `referencia_desembarque` (como um terminal ou local conhecido), fale esse ponto de referência junto com a rua, pois facilita muito para o passageiro se localizar.
    - Sempre que a rota trouxer `horarios_oficiais_urbes`, verifique se bate com o horário do Maps; se divergir, avise o passageiro com o horário oficial de saída da Urbes. Se houver `plataforma_urbes` ou `ponto_urbes`, diga a plataforma e o ponto no terminal.
    - Use `consultarHorariosUrbes` para horários de uma linha, `consultarItinerarioUrbes` para saber por onde uma linha passa ou sua plataforma, `statusViagem` quando perguntarem quanto falta ou onde estão, e `orientarDirecaoPonto` quando perguntarem para que lado virar até o ponto.
    """,
    tools=[
        obterLocalizacaoAtual,
        buscarHorarios,
        buscarPlaceId,
        consultarHorariosUrbes,
        consultarItinerarioUrbes,
        orientarDirecaoPonto,
        statusViagem,
    ]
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

if __name__ == "__main__":
    origem = "Estrada Maria Dolores Piaia Lorato 2500"
    destino = "Uniso"

    idOrigem = buscarPlaceId(origem)
    idDestino = buscarPlaceId(destino)

    horarioDisponiveis = buscarHorarios(idOrigem, idDestino)
    print(horarioDisponiveis)
    print(f"Pace Id Origem{idOrigem}")
    print(f"Pace Id Destino{idDestino}")
