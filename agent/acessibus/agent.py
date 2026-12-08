from google.adk.agents import Agent
import googlemaps
from typing import Optional, Union
from datetime import datetime
from dotenv import load_dotenv, find_dotenv
import os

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
        resultado = gmaps.reverse_geocode(
            (lat, lng),
            language="pt-BR",
            result_type=["street_address", "premise", "route"],
        )
        if not resultado:
            resultado = gmaps.reverse_geocode((lat, lng), language="pt-BR")

        endereco = resultado[0].get("formatted_address", f"{lat},{lng}") if resultado else f"{lat},{lng}"
        print(f"GPS resolvido: ({lat}, {lng}) -> {endereco}", flush=True)
        return {
            "disponivel": True,
            "coordenadas_origem": f"{lat},{lng}",
            "endereco": endereco,
        }
    except Exception as e:
        print(f"Erro no reverse_geocode: {e}", flush=True)
        return {
            "disponivel": True,
            "coordenadas_origem": f"{lat},{lng}",
            "endereco": f"{lat},{lng}",
        }


def buscarPlaceId(endereco: str, tool_context=None) -> Optional[str]:
    print(f"Buscando place id para: {endereco}", flush=True)
    try:
        geocode_kwargs = {
            "region": "br",
            "language": "pt-BR",
        }

        # Usa a localização real do usuário como viés geográfico (bounds ~15km)
        # para evitar que endereços genéricos caiam no centro de São Paulo
        if tool_context and hasattr(tool_context, "state"):
            user_lat = tool_context.state.get("user_lat")
            user_lng = tool_context.state.get("user_lng")
            if user_lat is not None and user_lng is not None and not (user_lat == 0 and user_lng == 0):
                delta = 0.15
                geocode_kwargs["bounds"] = {
                    "southwest": {"lat": user_lat - delta, "lng": user_lng - delta},
                    "northeast": {"lat": user_lat + delta, "lng": user_lng + delta},
                }

        resultadoGeocode = gmaps.geocode(endereco, **geocode_kwargs)

        if not resultadoGeocode:
            return None

        return resultadoGeocode[0]['place_id']
    except Exception as e:
        print(f"Erro no geocoding: {e}")
        return None


def buscarHorarios(id_origem: str, id_destino: str, horario_partida: Optional[str] = None, tool_context=None) -> Optional[Union[list, str]]:
    try:
        if not horario_partida:
            horario_partida = datetime.now()

        id_origem = (id_origem or "").strip()
        id_destino = (id_destino or "").strip()

        # Se o modelo passar marcador genérico de origem atual, usa as coordenadas exatas do GPS
        if id_origem.lower() in ("atual", "gps", "localizacao_atual", "minha_localizacao") and tool_context and hasattr(tool_context, "state"):
            u_lat = tool_context.state.get("user_lat")
            u_lng = tool_context.state.get("user_lng")
            if u_lat is not None and u_lng is not None and not (u_lat == 0 and u_lng == 0):
                id_origem = f"{u_lat},{u_lng}"

        # Permite usar coordenadas exatas "lat,lng" ou place_id diretamente
        origem_param = id_origem if "," in id_origem else f"place_id:{id_origem}"
        destino_param = id_destino if "," in id_destino else f"place_id:{id_destino}"
        print(f"Buscando horários de transporte público: origem={origem_param} -> destino={destino_param}", flush=True)

        resultadoHorarios = gmaps.directions(
            origin=origem_param,
            destination=destino_param,
            mode="transit",
            departure_time=horario_partida,
            language="pt-BR"
        )

        if not resultadoHorarios:
            print("Nenhuma rota de transporte público foi encontrada.")
            return None

        # Salva o ponto exato de desembarque do ônibus (arrival_stop) para o alerta de descida.
        # Só usa end_location da rota como fallback caso não haja trecho TRANSIT.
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
                    f"Destino de desembarque salvo no estado: '{stop_name}' "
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
    tools=[obterLocalizacaoAtual, buscarHorarios, buscarPlaceId]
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
    """,
    tools=[obterLocalizacaoAtual, buscarHorarios, buscarPlaceId]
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
