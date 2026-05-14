"""Config loaded from env vars or ~/.config/meeting-scheduler/config.json.

Required for DingTalk + email scheduling:
  DINGTALK_CALENDAR_MCP_URL   — full mcp.dingtalk.com webhook URL with key
  SMTP_HOST                    — default smtp.gmail.com
  SMTP_PORT                    — default 587
  SMTP_USER                    — sender email
  SMTP_PASS                    — sender SMTP app password
  ORGANIZER_NAME               — display name in invites (default: SMTP_USER local part)

Optional (for parse_meeting_request):
  OPENAI_BASE_URL              — flatkey or default openai
  OPENAI_API_KEY
  OPENAI_VISION_MODEL          — default gpt-4o
"""
from __future__ import annotations

import json
import os
from pathlib import Path

CONFIG_FILE = Path("~/.config/meeting-scheduler/config.json").expanduser()


def _load_config_file() -> dict:
    if not CONFIG_FILE.exists():
        return {}
    try:
        return json.loads(CONFIG_FILE.read_text())
    except Exception:
        return {}


_FILE_CFG = _load_config_file()


def get(key: str, default: str | None = None) -> str | None:
    """Env wins; falls back to config.json; falls back to default."""
    return os.environ.get(key) or _FILE_CFG.get(key) or default


def require(key: str) -> str:
    val = get(key)
    if not val:
        raise RuntimeError(
            f"missing config: {key}. Set as env var or in {CONFIG_FILE}"
        )
    return val


def organizer_name() -> str:
    return get("ORGANIZER_NAME") or (get("SMTP_USER", "").split("@")[0] or "Meeting Organizer")


def organizer_email() -> str:
    return require("SMTP_USER")
