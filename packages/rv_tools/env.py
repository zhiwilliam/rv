from __future__ import annotations

from pathlib import Path

from dotenv import load_dotenv

# Load repo-root .env if present
_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(_ROOT / ".env")
