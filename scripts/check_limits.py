"""Fail if any settings file is looser than config/hard_limits.yaml, or if secrets are tracked by git.

Usage:  python scripts/check_limits.py [settings files...]
        (no arguments = check every config/*.yaml except hard_limits.yaml)
Exit code 0 = OK, 1 = problem found (CI and update.sh stop on this).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def market_type(cfg: dict) -> str:
    """Forex, crypto (spot) or perps, judged from the settings."""
    if cfg.get("broker") == "perps" or any(":" in str(s) for s in cfg.get("symbols", [])):
        return "perps"
    return "crypto" if cfg.get("strategy", {}).get("periods_per_year") == 365 or "/" in str(cfg.get("symbols", [""])[0]) else "forex"


def check_file(path: Path, ceilings: dict) -> list[str]:
    """Problems in one settings file versus the hard limits."""
    cfg = yaml.safe_load(path.read_text())
    kind = market_type(cfg)
    c, r = ceilings[kind], cfg.get("risk", {})
    problems = []
    for key in ("max_gross_exposure", "max_position_pct", "daily_loss_limit_pct", "max_drawdown_stop_pct"):
        if key not in r:
            problems.append(f"{path.name}: risk.{key} is missing")
        elif r[key] > c[key]:
            problems.append(f"{path.name}: risk.{key} = {r[key]} is above the hard limit {c[key]} ({kind})")
    if kind == "crypto" and cfg.get("strategy", {}).get("allow_short") and not c.get("allow_short"):
        problems.append(f"{path.name}: shorting crypto is not allowed")
    if cfg.get("mode") not in ("paper", "live"):
        problems.append(f"{path.name}: mode must be paper or live")
    return problems


def check_git_secrets() -> list[str]:
    """Problems if .env, state/ or logs/ are tracked by git."""
    try:
        tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    except Exception:  # noqa: BLE001  (not a git repo: nothing to check)
        return []
    bad = [f for f in tracked if f == ".env" or f.startswith("state/") or f.startswith("logs/")]
    return [f"secret or private file tracked by git: {f}" for f in bad]


def main(argv: list[str]) -> int:
    """Check all settings files; exit 1 if any problem is found."""
    ceilings = yaml.safe_load((ROOT / "config" / "hard_limits.yaml").read_text())
    files = [Path(a) for a in argv] or [p for p in sorted((ROOT / "config").glob("*.yaml")) if p.name != "hard_limits.yaml"]
    problems = check_git_secrets()
    for f in files:
        problems += check_file(f, ceilings)
    for p in problems:
        print("LIMIT CHECK FAILED:", p)
    if not problems:
        print(f"Limit check OK ({len(files)} settings files)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
