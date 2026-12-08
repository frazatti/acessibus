import asyncio
import json
import os
import sys

# Garante imports do diretório agent/
AGENT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__)))
sys.path.insert(0, AGENT_DIR)

from acessibus.agent import obterLocalizacaoAtual, buscarPlaceId, buscarHorarios, consultarHorariosUrbes
from main import PositionRequest, update_position, health
from modules import runner as runner_mod


class FakeToolContext:
    def __init__(self, state):
        self.state = state


class FakeSession:
    def __init__(self, state):
        self.state = state


async def main():
    print("=== 1. Testando /health ===")
    h = await health()
    print("Health:", json.dumps(h, ensure_ascii=False))
    assert h["status"] == "ok"

    # Coordenada real em Sorocaba (próximo ao Centro/Campolim)
    sorocaba_lat = -23.505063
    sorocaba_lng = -47.456345
    state = {"user_lat": sorocaba_lat, "user_lng": sorocaba_lng}
    ctx = FakeToolContext(state)

    print("\n=== 2. Testando obterLocalizacaoAtual (Reverse Geocode real) ===")
    loc = obterLocalizacaoAtual(tool_context=ctx)
    print("Resultado:", json.dumps(loc, ensure_ascii=False))
    assert loc["disponivel"] is True
    assert loc["coordenadas_origem"] == f"{sorocaba_lat},{sorocaba_lng}"
    assert "place_id" not in loc, "obterLocalizacaoAtual nao deve retornar place_id para evitar snap impreciso"

    print("\n=== 3. Testando buscarPlaceId('Uniso') com viés de Sorocaba ===")
    dest_place_id = buscarPlaceId("Uniso", tool_context=ctx)
    print("Place ID destino (Uniso):", dest_place_id)
    assert dest_place_id, "Falha ao obter Place ID para Uniso"

    print("\n=== 4. Testando buscarHorarios (Routes API v2 / Fallback Transit real) ===")
    rotas = buscarHorarios(loc["coordenadas_origem"], dest_place_id, tool_context=ctx)
    assert rotas, "Nenhuma rota de ônibus retornada pela API do Google Maps"
    if isinstance(rotas, dict) and rotas.get("api") == "routes_v2":
        print("API usada: Routes API v2 (computeRoutes)!")
        print("Preferência:", rotas.get("preferencia"))
        print("Duração:", rotas.get("duracao_total"), "| Distância:", rotas.get("distancia_total"))
        print("Passos:", json.dumps(rotas.get("passos"), ensure_ascii=False, indent=2))
    else:
        print("API usada: Directions Legacy (fallback)")
        leg = rotas[0]["legs"][0]
        print("Origem da rota:", leg.get("start_address"))
        print("Destino da rota:", leg.get("end_address"))
        print("Duração:", leg.get("duration", {}).get("text"), "| Distância:", leg.get("distance", {}).get("text"))
    print("Ponto de desembarque salvo no state:", state.get("target_stop_name"), (state.get("target_lat"), state.get("target_lng")))
    assert "target_lat" in state and "target_lng" in state
    assert state.get("alert_stage") == 0

    print("\n=== 5. Testando máquina de alertas (/update-position) E2E ===")
    sid = "sessao_e2e_test"
    runner_mod.active_sessions[sid] = FakeSession(state)

    injected_messages = []

    class FakeQueue:
        def send_content(self, content):
            text = content.parts[0].text if content.parts else ""
            injected_messages.append(text)

    runner_mod.active_audio_sessions[sid] = FakeQueue()

    t_lat = state["target_lat"]
    t_lng = state["target_lng"]

    # Passo A: Longe (~1100m) -> não dispara alerta
    r1 = await update_position(PositionRequest(sessionID=sid, userID="admin", lat=t_lat + 0.01, lng=t_lng))
    print("A (longe ~1100m):", r1["status"], f"{int(r1['distance'])}m", "stage=", r1["stage"])
    assert r1["status"] == "ok" and len(injected_messages) == 0

    # Passo B: Aproximando (~220m < 300m) -> dispara alerta estágio 1
    r2 = await update_position(PositionRequest(sessionID=sid, userID="admin", lat=t_lat + 0.002, lng=t_lng))
    print("B (aproximando ~220m):", r2["status"], f"{int(r2['distance'])}m", "stage=", r2["stage"])
    assert r2["status"] == "alert_sent" and r2["stage"] == 1 and len(injected_messages) == 1

    # Passo C: Ainda perto (~165m) -> NÃO deve dar spam!
    r3 = await update_position(PositionRequest(sessionID=sid, userID="admin", lat=t_lat + 0.0015, lng=t_lng))
    print("C (ainda perto ~165m):", r3["status"], f"{int(r3['distance'])}m", "stage=", r3["stage"])
    assert r3["status"] == "ok" and r3["stage"] == 1 and len(injected_messages) == 1

    # Passo D: Chegando no ponto (~22m < 50m) -> dispara alerta estágio 2
    r4 = await update_position(PositionRequest(sessionID=sid, userID="admin", lat=t_lat + 0.0002, lng=t_lng))
    print("D (chegando ~22m):", r4["status"], f"{int(r4['distance'])}m", "stage=", r4["stage"])
    assert r4["status"] == "alert_sent" and r4["stage"] == 2 and len(injected_messages) == 2

    # Passo E: No ponto (~10m) -> NÃO deve dar spam!
    r5 = await update_position(PositionRequest(sessionID=sid, userID="admin", lat=t_lat + 0.00009, lng=t_lng))
    print("E (no ponto ~10m):", r5["status"], f"{int(r5['distance'])}m", "stage=", r5["stage"])
    assert r5["status"] == "ok" and r5["stage"] == 2 and len(injected_messages) == 2

    print("\nMensagens injetadas no agente de voz:")
    for i, m in enumerate(injected_messages, 1):
        print(f"  {i}. {m}")

    print("\n=== 6. Testando consultarHorariosUrbes('52') (validação de cache 24h) ===")
    u52 = consultarHorariosUrbes("52")
    print("Urbes linha 52:", json.dumps(u52, ensure_ascii=False))
    assert u52["encontrada"] is True
    assert "cache" in u52["fonte"], f"Esperava cache na segunda consulta, veio {u52['fonte']}"

    print("\nTODOS OS TESTES E2E PASSARAM COM SUCESSO!")


if __name__ == "__main__":
    asyncio.run(main())
