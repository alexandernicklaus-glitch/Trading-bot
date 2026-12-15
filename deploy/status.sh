#!/usr/bin/env bash
# Quick health check:  bash deploy/status.sh
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$APP_DIR"
echo "== Code version:  $(git log -1 --format='%h %s (%cr)' 2>/dev/null)"
echo "== Kill switch:   $( [ -f KILL ] && cat KILL || echo off )"
for f in config/fx.yaml config/crypto.yaml; do
  [ -f "$f" ] && echo "== $f: $(grep -E '^(mode|broker|live_confirmed):' "$f" | tr '\n' ' ')"
done
echo; echo "== Next scheduled runs"
systemctl list-timers 'trading-bot-*' --no-pager 2>/dev/null || echo "(timers not installed)"
for s in fx crypto update; do
  echo; echo "== Last result: $s"
  systemctl show "trading-bot-$s.service" -p Result -p ExecMainExitTimestamp --no-pager 2>/dev/null
  [ -f "logs/$s-run.log" ] && tail -n 8 "logs/$s-run.log"
  [ "$s" = update ] && [ -f logs/update.log ] && tail -n 5 logs/update.log
done
echo; echo "== Safety state"
for f in state/*.json; do [ -f "$f" ] && echo "$f: $(tr -d '\n ' < "$f")"; done
