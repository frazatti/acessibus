#!/usr/bin/env bash
# Instala o auto-updater do AcessiBus como systemd timer (execução a cada 1 minuto).
# Uso na VM:
#   sudo bash deploy/install-auto-update.sh
# Variáveis opcionais:
#   APP_DIR=/caminho/do/acessibus APP_USER=seu_usuario BRANCH=main sudo -E bash deploy/install-auto-update.sh
set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
  echo "Execute com sudo: sudo bash deploy/install-auto-update.sh" >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_APP_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
APP_DIR="${APP_DIR:-$DEFAULT_APP_DIR}"
APP_USER="${APP_USER:-${SUDO_USER:-ubuntu}}"
DETECTED_BRANCH="$(git -C "$APP_DIR" rev-parse --abbrev-ref HEAD 2>/dev/null || echo main)"
BRANCH="${BRANCH:-$DETECTED_BRANCH}"

echo "Instalando acessibus-update..."
echo "  APP_DIR  = $APP_DIR"
echo "  APP_USER = $APP_USER"
echo "  BRANCH   = $BRANCH"

install -m 0755 "$SCRIPT_DIR/auto-update.sh" /usr/local/sbin/acessibus-update

cat >/etc/systemd/system/acessibus-update.service <<EOF
[Unit]
Description=AcessiBus GitOps Auto-Updater
After=network-online.target docker.service
Wants=network-online.target

[Service]
Type=oneshot
Environment=APP_DIR=$APP_DIR
Environment=APP_USER=$APP_USER
Environment=BRANCH=$BRANCH
ExecStart=/usr/local/sbin/acessibus-update
EOF

cat >/etc/systemd/system/acessibus-update.timer <<EOF
[Unit]
Description=Run AcessiBus Auto-Updater every minute

[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
Unit=acessibus-update.service

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now acessibus-update.timer

echo "Instalado com sucesso!"
echo "  Ver logs:   journalctl -u acessibus-update -f"
echo "  Status:     systemctl status acessibus-update.timer"
echo "  Pausar:     sudo systemctl disable --now acessibus-update.timer"
