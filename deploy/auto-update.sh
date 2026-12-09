#!/usr/bin/env bash
# Mantém a VM do AcessiBus atualizada com origin/main sem precisar logar via SSH.
# Instalado via deploy/install-auto-update.sh em /usr/local/sbin/acessibus-update
# e executado a cada 1 minuto pelo systemd timer (acessibus-update.timer).
#
# Comportamento:
#   1. Faz git fetch + merge --ff-only de origin/main.
#   2. Analisa o diff para evitar rebuilds desnecessários:
#      - Só mudou prototipo-front/dist/: Nginx serve na hora (0s, sem restart).
#      - Mudou apenas código Python em backend/: `docker compose restart backend` (~2s).
#      - Mudou backend/Dockerfile ou backend/requirements.txt: rebuild com BuildKit.
#      - Mudou docker-compose.yml: recria containers sem rebuild.
#      - Mudou prototipo-front/nginx.conf: recarrega/reinicia o frontend.
#   3. Antes de reiniciar o backend, consulta /health dentro do container: se houver
#      chamadas de voz ativas, aguarda encerrarem (até MAX_WAIT_MIN minutos).
#
# Logs:   journalctl -u acessibus-update -f
# Pausar: sudo systemctl disable --now acessibus-update.timer
set -euo pipefail

APP_DIR=${APP_DIR:-/srv/acessibus}
APP_USER=${APP_USER:-ubuntu}
BRANCH=${BRANCH:-main}
STATE_DIR=${STATE_DIR:-/var/lib/acessibus-update}
MAX_WAIT_MIN=${MAX_WAIT_MIN:-30}

mkdir -p "$STATE_DIR"
exec 9>"$STATE_DIR/lock"
flock -n 9 || exit 0 # execução anterior ainda em andamento; tenta no próximo minuto

home=$(getent passwd "$APP_USER" | cut -d: -f6)
as_app() {
  runuser -u "$APP_USER" -- env HOME="$home" "$@"
}
repo() { as_app git -C "$APP_DIR" "$@"; }

backend_health() {
  docker compose -f "$APP_DIR/docker-compose.yml" exec -T backend \
    curl -fsS -m 2 "http://127.0.0.1:8000/health" 2>/dev/null || true
}

json_field() {
  python3 -c 'import json,sys; d=json.loads(sys.stdin.read() or "{}"); print(d.get(sys.argv[1], ""))' "$1" 2>/dev/null || true
}

# ---- 1. Verifica atualizações em origin/main
repo fetch --quiet origin "$BRANCH"
before=$(repo rev-parse HEAD)
target=$(repo rev-parse "origin/$BRANCH")

# Verifica se já há um commit pendente aguardando chamadas encerrarem
pending_sha=""
pending_action=""
pending_since=""
if [ -f "$STATE_DIR/pending" ]; then
  read -r pending_sha pending_action pending_since < "$STATE_DIR/pending" || true
fi

action="$pending_action"

if [ "$before" != "$target" ]; then
  # Evita loop infinito se esse commit já falhou ao subir
  if [ "$(cat "$STATE_DIR/failed" 2>/dev/null || true)" = "$target" ]; then
    exit 0
  fi

  changed_files=$(repo diff --name-only "$before" "$target")

  if ! repo merge --ff-only --quiet "$target"; then
    echo "Não foi possível fazer fast-forward em $APP_DIR para origin/$BRANCH (há alterações locais?)." >&2
    exit 1
  fi
  echo "Atualizado para $(repo log -1 --format='%h %s')"

  if echo "$changed_files" | grep -q '^deploy/'; then
    echo "deploy/ mudou: rode 'sudo bash $APP_DIR/deploy/install-auto-update.sh' na VM para atualizar o script."
  fi

  # Decide a ação mínima necessária para evitar rebuilds lentos
  new_action="none"
  if echo "$changed_files" | grep -Eq '^(backend/Dockerfile|backend/requirements\.txt)$'; then
    new_action="rebuild"
  elif echo "$changed_files" | grep -q '^docker-compose\.yml$'; then
    new_action="recreate"
  elif echo "$changed_files" | grep -q '^backend/'; then
    new_action="restart-backend"
  fi

  if echo "$changed_files" | grep -q '^prototipo-front/nginx\.conf$'; then
    if [ "$new_action" = "none" ]; then
      new_action="restart-frontend"
    elif [ "$new_action" = "restart-backend" ]; then
      new_action="restart-all"
    fi
  fi

  # Se já havia uma ação pendente mais forte, preserva
  if [ "$action" = "rebuild" ] || [ "$new_action" = "rebuild" ]; then
    action="rebuild"
  elif [ "$action" = "recreate" ] || [ "$new_action" = "recreate" ]; then
    action="recreate"
  elif [ "$new_action" != "none" ]; then
    action="$new_action"
  fi

  if [ "$action" = "none" ]; then
    echo "Apenas arquivos estáticos/documentação atualizados — nenhum restart necessário."
    rm -f "$STATE_DIR/pending" "$STATE_DIR/failed"
    exit 0
  fi

  pending_sha="$target"
  pending_since=$(date +%s)
  echo "$pending_sha $action $pending_since" > "$STATE_DIR/pending"
fi

# Nada pendente para aplicar
[ -z "$action" ] && exit 0

# ---- 2. Aguarda chamadas de voz ativas antes de reiniciar o backend
if [ "$action" != "restart-frontend" ]; then
  status=$(backend_health)
  active_calls=$(json_field active_audio_sessions <<<"$status")
  active_calls=${active_calls:-0}
  now=$(date +%s)
  since=${pending_since:-$now}

  if [ -n "$status" ] && [ "$active_calls" != "0" ] && [ $((now - since)) -lt $((MAX_WAIT_MIN * 60)) ]; then
    echo "Atualização ($action) aguardando $active_calls chamada(s) de voz encerrarem (máx ${MAX_WAIT_MIN} min)..."
    exit 0
  fi
fi

# ---- 3. Aplica a atualização seletiva via Docker Compose
echo "Aplicando atualização ($action) para commit ${pending_sha:0:7}..."
export DOCKER_BUILDKIT=1
export COMPOSE_DOCKER_CLI_BUILD=1

case "$action" in
  rebuild)
    docker compose -f "$APP_DIR/docker-compose.yml" up -d --build --remove-orphans
    docker image prune -f >/dev/null 2>&1 || true
    ;;
  recreate)
    docker compose -f "$APP_DIR/docker-compose.yml" up -d --remove-orphans
    ;;
  restart-backend)
    docker compose -f "$APP_DIR/docker-compose.yml" restart backend
    ;;
  restart-frontend)
    docker compose -f "$APP_DIR/docker-compose.yml" restart frontend
    ;;
  restart-all)
    docker compose -f "$APP_DIR/docker-compose.yml" restart backend frontend
    ;;
esac

# ---- 4. Valida saúde do backend após a atualização
for _ in $(seq 1 20); do
  if [ "$(backend_health | json_field status)" = "ok" ]; then
    rm -f "$STATE_DIR/pending" "$STATE_DIR/failed"
    echo "AcessiBus atualizado e saudável (${pending_sha:0:7})."
    exit 0
  fi
  sleep 1
done

echo "$pending_sha" > "$STATE_DIR/failed"
rm -f "$STATE_DIR/pending"
echo "ERRO: backend não respondeu /health após atualização (${pending_sha:0:7})." >&2
docker compose -f "$APP_DIR/docker-compose.yml" logs --tail 40 backend >&2 || true
exit 1
