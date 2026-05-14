"""LLM-driven meeting intent parser.

Given a screenshot path or raw chat text, return structured intent:
  {intent, contact_name, contact_email, contact_tz, summary, proposed_times}

Uses any OpenAI-compatible vision model (OpenAI, flatkey, etc.). If
OPENAI_API_KEY is not set, returns a stub indicating LLM unavailable.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from . import config


SYSTEM_PROMPT = """You parse meeting-scheduling chat exchanges (WeChat / Slack / iMessage).

From the input, extract:
{
  "intent": "meeting" | "other",
  "contact_name": "their name as it appears",
  "contact_email": "if mentioned, else empty",
  "contact_tz": "IANA tz like 'Asia/Shanghai' or 'America/Los_Angeles' if you can infer, else empty",
  "summary": "what the meeting is about — one short phrase",
  "proposed_times": ["natural-language times the contact suggested, e.g. 'tomorrow 2pm', 'next Monday afternoon'"],
  "duration_min": 30 | 60 | 120 | null,
  "location_hint": "office / online / cafe / null"
}

Return strict JSON only. No markdown fences, no commentary."""


def _client():
    try:
        from openai import OpenAI  # type: ignore
    except ImportError:
        return None
    api_key = config.get("OPENAI_API_KEY")
    if not api_key:
        return None
    return OpenAI(
        base_url=config.get("OPENAI_BASE_URL"),
        api_key=api_key,
    )


def parse(image_path: str | None = None, text: str | None = None) -> dict[str, Any]:
    """Parse meeting intent from screenshot OR plain text. One of the two required."""
    if not image_path and not text:
        return {"intent": "other", "error": "must provide image_path or text"}

    cli = _client()
    if cli is None:
        return {"intent": "other", "error": "OPENAI_API_KEY not configured — cannot parse"}

    model = config.get("OPENAI_VISION_MODEL", "gpt-4o")

    if image_path:
        p = Path(image_path).expanduser()
        if not p.exists():
            return {"intent": "other", "error": f"image not found: {image_path}"}
        b64 = base64.b64encode(p.read_bytes()).decode()
        ext = p.suffix.lstrip(".").lower() or "png"
        mime = f"image/{ext if ext != 'jpg' else 'jpeg'}"
        content = [
            {"type": "text", "text": "Parse this WeChat/Slack screenshot:"},
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}},
        ]
    else:
        content = [{"type": "text", "text": f"Parse this chat text:\n\n{text}"}]

    try:
        resp = cli.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": content},
            ],
            response_format={"type": "json_object"},
            timeout=45,
        )
        raw = resp.choices[0].message.content.strip()
    except Exception as e:
        return {"intent": "other", "error": f"LLM call failed: {e}"}

    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return {"intent": "other", "error": "LLM returned non-JSON", "raw": raw[:300]}
