#!/usr/bin/env bash
# Safe update: pull approved code from main, re-test, and roll back if anything fails.
# Runs daily from trading-bot-update.timer, or by hand:  bash deploy/update.sh
set -uo pipefail
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP_DIR"
PY=.venv/bin/python
mkdir -p state logs
alert() { $PY scripts/alert.py "$1"; }

# Never update while a trading run is in progress.
exec 7>state/update.lock;            flock -n 7 || { echo "update already running"; exit 0; }
exec 8>state/config_fx.yaml.lock;     flock -n 8 || { echo "forex run in progress, try later"; exit 0; }
exec 9>state/config_crypto.yaml.lock; flock -n 9 || { echo "crypto run in progress, try later"; exit 0; }

OLD=$(git rev-parse HEAD)
git fetch -q origin main || { alert "UPDATE: could not reach GitHub"; exit 1; }
NEW=$(git rev-parse origin/main)
if [ "$OLD" = "$NEW" ]; then echo "$(date) already up to date ($OLD)"; exit 0; fi

echo "$(date) updating $OLD -> $NEW"
if ! git merge -q --ff-only origin/main; then
  alert "UPDATE: local changes on the server block the update. Run 'git status' in $APP_DIR"
  exit 1
fi

check() {
  .venv/bin/pip install -q -r requirements.txt ccxt &&
  $PY -m pytest -q &&
  $PY scripts/check_limits.py config/fx.yaml config/crypto.yaml
}

if check; then
  alert "UPDATE OK: now running $(git log -1 --format='%h %s')"
else
  git reset -q --hard "$OLD"
  .venv/bin/pip install -q -r requirements.txt ccxt
  alert "UPDATE FAILED and was ROLLED BACK to ${OLD:0:7}. Tests or limit check failed: see logs/update.log"
  exit 1
fi
