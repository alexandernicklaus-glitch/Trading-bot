"""Load settings from config/settings.yaml and secrets from .env."""
from __future__ import annotations

import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def load_settings(path: str | None = None) -> dict:
    """Load a settings file (and .env secrets); checks the mode is paper or live."""
    load_dotenv(ROOT / ".env")
    p = Path(path) if path else ROOT / "config" / "settings.yaml"
    if not p.exists():
        p = ROOT / "config" / "settings.example.yaml"
    with open(p) as f:
        cfg = yaml.safe_load(f)
    if cfg.get("mode") not in ("paper", "live"):
        raise ValueError("mode must be 'paper' or 'live'")
    return cfg


def env(name: str, default: str | None = None) -> str | None:
    """Read a secret or setting from the environment (.env)."""
    return os.environ.get(name, default)
