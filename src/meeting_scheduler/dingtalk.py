"""DingTalk Calendar client.

Talks to the DingTalk MCP gateway webhook URL directly via JSON-RPC over HTTP
(MCP Streamable HTTP transport). No mcporter / Node.js / Bun dependency.

User obtains the webhook URL from https://mcp.dingtalk.com — it includes the
auth `?key=...` query string. Set as DINGTALK_CALENDAR_MCP_URL env or in the
config file.
"""
from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from . import config


# Tool names that DingTalk MCP exposes (verified 2026-05).
TOOL_LIST = "list_calendar_events"
TOOL_CREATE = "create_calendar_event"
TOOL_UPDATE = "update_calendar_event"   # NOTE: cannot change start/end — use delete+create
TOOL_DELETE = "delete_calendar_event"
TOOL_GET = "get_calendar_detail"


@dataclass
class Event:
    id: str
    summary: str
    start_iso: str
    end_iso: str
    description: str = ""
    location: str = ""
    online_url: str = ""
    online_room_code: str = ""

    @classmethod
    def from_api(cls, raw: dict) -> "Event":
        s = (raw.get("start") or {}).get("dateTime") or ""
        e = (raw.get("end") or {}).get("dateTime") or ""
        info = (raw.get("onlineMeetingInfo") or {}).get("extraInfo") or {}
        return cls(
            id=raw.get("id", ""),
            summary=raw.get("summary", ""),
            start_iso=s,
            end_iso=e,
            description=raw.get("description", ""),
            location=raw.get("location", ""),
            online_url=info.get("extraUrl") or "",
            online_room_code=info.get("roomCode") or "",
        )


class DingTalkClient:
    """Minimal MCP-over-HTTP client for DingTalk Calendar.

    Uses the JSON-RPC 2.0 envelope. Stateless: no `initialize` handshake required
    by the DingTalk gateway (verified via tools/list working directly).
    """

    def __init__(self, url: str | None = None, timeout: float = 30.0):
        self.url = url or config.require("DINGTALK_CALENDAR_MCP_URL")
        self._client = httpx.Client(timeout=timeout)
        self._initialized = False

    def close(self) -> None:
        self._client.close()

    def _rpc(self, method: str, params: dict | None = None) -> Any:
        body = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": method,
            "params": params or {},
        }
        r = self._client.post(
            self.url,
            json=body,
            headers={"Accept": "application/json, text/event-stream",
                     "Content-Type": "application/json"},
        )
        r.raise_for_status()
        ctype = r.headers.get("content-type", "")
        if ctype.startswith("text/event-stream"):
            # Parse SSE — single message, look for `data:` line containing JSON
            payload = None
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    payload = json.loads(line[5:].strip())
                    break
            if payload is None:
                raise RuntimeError(f"empty SSE response: {r.text[:300]}")
        else:
            payload = r.json()

        if "error" in payload and payload["error"]:
            err = payload["error"]
            raise RuntimeError(f"MCP error {err.get('code')}: {err.get('message')}")
        return payload.get("result", {})

    def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        try:
            self._rpc("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "mcp-meeting-scheduler", "version": "0.1.0"},
            })
        except Exception:
            # Some gateways accept tools/call without initialize — ignore handshake errors
            pass
        self._initialized = True

    def list_tools(self) -> list[dict]:
        self._ensure_initialized()
        result = self._rpc("tools/list")
        return result.get("tools", [])

    def call_tool(self, name: str, arguments: dict) -> dict:
        """Call an MCP tool, return the unwrapped result dict."""
        self._ensure_initialized()
        result = self._rpc("tools/call", {"name": name, "arguments": arguments})
        # MCP wraps responses: result.content[] contains text blocks
        content = result.get("content") or []
        if content and isinstance(content, list) and content[0].get("type") == "text":
            text = content[0].get("text", "")
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return {"_raw": text}
        return result

    # ── high-level operations ────────────────────────────────────────────────

    def list_events(self, start: datetime, end: datetime) -> list[Event]:
        raw = self.call_tool(TOOL_LIST, {
            "startTime": int(start.timestamp() * 1000),
            "endTime": int(end.timestamp() * 1000),
        })
        events = (raw.get("result", {}).get("events") or
                  raw.get("events") or [])
        return [Event.from_api(e) for e in events]

    def create_event(self, summary: str, start: datetime, end: datetime,
                     description: str = "", location: str = "",
                     attendee_emails: list[str] | None = None) -> Event:
        """Create a DingTalk event. Returns parsed Event with online URL if generated.

        NOTE: DingTalk's `attendees` param expects internal DingTalk userIds, NOT
        external emails. External invitees ride along via the separate .ics email.
        We pass `freeBusy=busy` so the slot blocks your calendar.
        """
        params = {
            "summary": summary,
            "description": description,
            "location": location,
            "freeBusy": "busy",
            "timeZone": str(start.tzinfo) if start.tzinfo else "Asia/Shanghai",
            "start": {
                "dateTime": start.isoformat(timespec="seconds"),
                "timeZone": str(start.tzinfo) if start.tzinfo else "Asia/Shanghai",
            },
            "end": {
                "dateTime": end.isoformat(timespec="seconds"),
                "timeZone": str(end.tzinfo) if end.tzinfo else "Asia/Shanghai",
            },
        }
        raw = self.call_tool(TOOL_CREATE, params)
        ev_data = raw.get("result") or raw
        return Event.from_api(ev_data)

    def delete_event(self, event_id: str) -> bool:
        raw = self.call_tool(TOOL_DELETE, {"eventId": event_id})
        return bool(raw.get("success", True))

    def update_event_meta(self, event_id: str, summary: str | None = None,
                          description: str | None = None, location: str | None = None) -> bool:
        """Update event title / description / location ONLY.

        DingTalk's update_calendar_event silently ignores start/end changes, so for
        time changes use delete_event + create_event instead.
        """
        params: dict[str, Any] = {"eventId": event_id}
        if summary is not None:
            params["summary"] = summary
        if description is not None:
            params["description"] = description
        if location is not None:
            params["location"] = location
        raw = self.call_tool(TOOL_UPDATE, params)
        return bool(raw.get("success", True))

    def busy_intervals(self, start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        out: list[tuple[datetime, datetime]] = []
        for ev in self.list_events(start, end):
            if not ev.start_iso or not ev.end_iso:
                continue
            try:
                s = datetime.fromisoformat(ev.start_iso.replace("Z", "+00:00"))
                e = datetime.fromisoformat(ev.end_iso.replace("Z", "+00:00"))
                out.append((s, e))
            except ValueError:
                pass
        return out


# Module-level convenience singleton
_default_client: DingTalkClient | None = None


def client() -> DingTalkClient:
    global _default_client
    if _default_client is None:
        _default_client = DingTalkClient()
    return _default_client
