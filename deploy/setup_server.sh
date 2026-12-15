#!/usr/bin/env bash
# One-command setup for a fresh Ubuntu 22.04/24.04 cloud server (one server per team member).
#
#   ssh you@your-server
#   git clone <your team's private repo> ~/trading-bot
#   bash ~/trading-bot/deploy/setup_server.sh
#
# What it does: installs Python, creates the virtual environment, installs the bot,
# creates your personal settings and .env (if missing), runs the safety tests and the
# limit check, and installs systemd timers that run the bot on schedule (Sydney time).
# It never switches anything to live mode.
set -euo pipefail

APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUN_USER="$(whoami)"
cd "$APP_DIR"

echo "==> 1/6 System packages"
sudo apt-get update -qq
sudo apt-get install -y -qq python3 python3-venv python3-pip git unattended-upgrades
sudo timedatectl set-timezone Australia/Sydney

echo "==> 2/6 Python environment"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt ccxt

echo "==> 3/6 Personal settings (kept out of git)"
[ -f config/fx.yaml ]     || cp config/settings.forex.example.yaml  config/fx.yaml
[ -f config/crypto.yaml ] || cp config/settings.crypto.example.yaml config/crypto.yaml
[ -f .env ]               || cp .env.example .env
chmod 600 .env
mkdir -p logs state

echo "==> 4/6 Safety checks"
.venv/bin/python -m pytest -q
.venv/bin/python scripts/check_limits.py config/fx.yaml config/crypto.yaml

echo "==> 5/6 Schedules (systemd timers)"
for unit in deploy/systemd/*.service deploy/systemd/*.timer; do
  sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__USER__|$RUN_USER|g" "$unit" \
    | sudo tee "/etc/systemd/system/$(basename "$unit")" >/dev/null
done
sudo systemctl daemon-reload
sudo systemctl enable --now trading-bot-fx.timer trading-bot-crypto.timer trading-bot-update.timer

echo "==> 6/6 Done"
systemctl list-timers 'trading-bot-*' --no-pager || true
cat <<EOF

Next steps:
  1. Edit .env           (OANDA token, optional Telegram alerts)    nano $APP_DIR/.env
  2. Edit your settings  (account_name, broker: oanda / crypto)     nano $APP_DIR/config/fx.yaml
  3. Dry run by hand:    cd $APP_DIR && .venv/bin/python run_bot.py --config config/fx.yaml --dry-run
  4. Check status any time:  bash $APP_DIR/deploy/status.sh
Everything stays in PAPER mode until you change mode AND live_confirmed in your settings.
EOF
