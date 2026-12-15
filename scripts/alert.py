"""Send an alert from the command line:  python scripts/alert.py "message" """
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bot.config import load_settings  # noqa: E402  (loads .env)
from bot.notify import alert  # noqa: E402

load_settings()
alert(" ".join(sys.argv[1:]) or "test alert from the trading bot")
