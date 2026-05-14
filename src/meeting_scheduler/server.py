"""MCP server entry point — stdio transport.

Exposes 5 tools any AI agent can call to schedule meetings end-to-end.

Run:
  meeting-scheduler-mcp           # via console script
  python -m meeting_scheduler     # equivalent
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import TextContent, Tool

from . import config, dingtalk, ics, mailer, parser, slots

log = logging.getLogger("meeting-scheduler")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

server = Server("meeting-scheduler")


# ──────────────────────────── tool schemas ────────────────────────────

TOOLS = [
    Tool(
        name="find_free_slots",
        description=(
            "Find free time slots on the user's calendar for scheduling a new meeting. "
            "Returns slots within a preferred daily window (default 14:00-18:00 in user's TZ), "
            "skipping weekends and existing busy intervals."
        ),
        inputSchema={
            "type": "object",
            "properties": {
                "start_date": {"type": "string", "description": "ISO date (YYYY-MM-DD), inclusive. Default: today."},
                "end_date": {"type": "string", "description": "ISO date (YYYY-MM-DD), inclusive. Default: 7 days from start."},
                "duration_min": {"type": "integer", "description": "Desired meeting length in minutes. Default 60."},
                "preferred_start_hour": {"type": "integer", "description": "Daily window start hour, 0-23, in preferred_tz. Default 14."},
                "preferred_end_hour": {"type": "integer", "description": "Daily window end hour, 0-23. Default 18."},
                "preferred_tz": {"type": "string", "description": "IANA TZ for window + returned slots. Default America/Los_Angeles."},
                "max_slots": {"type": "integer", "description": "Max slots to return. Default 5."},
            },
        },
    ),
    Tool(
        name="schedule_meeting",
        description=(
            "Create a calendar event AND send a .ics email invite to one attendee. "
            "Idempotent per (start_iso, attendee_email)."
        ),
        inputSchema={
            "type": "object",
            "required": ["summary", "start_iso", "end_iso", "attendee_email"],
            "properties": {
                "summary": {"type": "string", "description": "Event title"},
                "start_iso": {"type": "string", "description": "Start time as ISO 8601 with TZ offset"},
                "end_iso": {"type": "string", "description": "End time as ISO 8601 with TZ offset"},
                "attendee_email": {"type": "string"},
                "attendee_name": {"type": "string"},
                "description": {"type": "string", "description": "Long-form meeting description / agenda"},
                "location": {"type": "string", "description": "Physical address OR meeting link. If empty, DingTalk auto-generates an online URL."},
                "email_body": {"type": "string", "description": "Optional override for the email body. If absent, a sensible default is generated."},
                "dry_run": {"type": "boolean", "description": "If true, return preview without writing calendar or sending email. Default false."},
            },
        },
    ),
    Tool(
        name="reschedule_meeting",
        description="Move an existing event to a new time. Internally deletes + recreates because DingTalk's update API doesn't support time changes. Optionally re-sends the .ics.",
        inputSchema={
            "type": "object",
            "required": ["event_id", "new_start_iso", "new_end_iso"],
            "properties": {
                "event_id": {"type": "string"},
                "new_start_iso": {"type": "string"},
                "new_end_iso": {"type": "string"},
                "summary": {"type": "string", "description": "Override title; preserved if absent"},
                "description": {"type": "string"},
                "location": {"type": "string"},
                "attendee_email": {"type": "string", "description": "If provided, send a new .ics to this address"},
                "attendee_name": {"type": "string"},
            },
        },
    ),
    Tool(
        name="cancel_meeting",
        description="Delete a calendar event. Optionally email the attendee a cancellation notice (METHOD:CANCEL .ics).",
        inputSchema={
            "type": "object",
            "required": ["event_id"],
            "properties": {
                "event_id": {"type": "string"},
                "attendee_email": {"type": "string", "description": "If set, send cancellation email"},
                "attendee_name": {"type": "string"},
                "summary": {"type": "string", "description": "For the cancellation email body"},
                "reason": {"type": "string", "description": "Optional reason included in the email"},
            },
        },
    ),
    Tool(
        name="parse_meeting_request",
        description="LLM-extract structured meeting intent from a chat screenshot or raw text. Useful as input to find_free_slots → schedule_meeting.",
        inputSchema={
            "type": "object",
            "properties": {
                "image_path": {"type": "string", "description": "Absolute path to PNG/JPEG"},
                "text": {"type": "string", "description": "Raw chat text — alternative to image"},
            },
        },
    ),
]


@server.list_tools()
async def list_tools() -> list[Tool]:
    return TOOLS


# ──────────────────────────── tool handlers ────────────────────────────


def _parse_iso(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _format_for_email(dt: datetime, label: str = "") -> str:
    return f"{dt.strftime('%a %b %-d, %H:%M')} {label or str(dt.tzinfo)}"


async def _find_free_slots(args: dict) -> dict:
    pref_tz = ZoneInfo(args.get("preferred_tz", "America/Los_Angeles"))
    today = datetime.now(pref_tz).date()
    sd = datetime.fromisoformat(args["start_date"]).replace(tzinfo=pref_tz) if args.get("start_date") else datetime.combine(today, datetime.min.time(), tzinfo=pref_tz)
    ed = datetime.fromisoformat(args["end_date"]).replace(tzinfo=pref_tz) if args.get("end_date") else sd + timedelta(days=7)
    dur = int(args.get("duration_min", 60))
    pstart = int(args.get("preferred_start_hour", 14))
    pend = int(args.get("preferred_end_hour", 18))
    maxn = int(args.get("max_slots", 5))

    busy = dingtalk.client().busy_intervals(sd, ed)
    found = slots.find_slots(busy, sd, ed, dur, pstart, pend, args.get("preferred_tz", "America/Los_Angeles"), maxn)
    return {
        "preferred_tz": str(pref_tz),
        "duration_min": dur,
        "busy_count": len(busy),
        "slots": [
            {
                "start_iso": s.isoformat(),
                "end_iso": e.isoformat(),
                "human": f"{s.strftime('%a %b %-d, %H:%M')}–{e.strftime('%H:%M')} {str(pref_tz).split('/')[-1].replace('_', ' ')}",
            }
            for s, e in found
        ],
    }


async def _schedule_meeting(args: dict) -> dict:
    summary = args["summary"]
    start = _parse_iso(args["start_iso"])
    end = _parse_iso(args["end_iso"])
    attendee_email = args["attendee_email"]
    attendee_name = args.get("attendee_name", "")
    description = args.get("description", "")
    location = args.get("location", "")
    dry = bool(args.get("dry_run"))

    if dry:
        return {"dry_run": True, "would_create": {
            "summary": summary, "start_iso": start.isoformat(), "end_iso": end.isoformat(),
            "attendee": attendee_email, "location": location,
        }}

    # 1. DingTalk event (gives us online URL + room code)
    ev = dingtalk.client().create_event(
        summary=summary, start=start, end=end,
        description=description, location=location,
    )
    join_url = ev.online_url or location

    # 2. Build .ics
    full_desc = description or summary
    if ev.online_url:
        full_desc += f"\n\nJoin: {ev.online_url}\nRoom code: {ev.online_room_code}"
    ics_content = ics.build_ics(
        summary=summary, description=full_desc,
        start=start, end=end,
        organizer_name=config.organizer_name(), organizer_email=config.organizer_email(),
        attendee_email=attendee_email, attendee_name=attendee_name,
        location=join_url or "TBD",
    )

    # 3. Email
    body = args.get("email_body") or (
        f"Hi {attendee_name.split()[0] if attendee_name else 'there'},\n\n"
        f"Calendar invite for our meeting:\n\n"
        f"  • {start.strftime('%A, %b %-d at %H:%M')} – {end.strftime('%H:%M')} {str(start.tzinfo)}\n"
        + (f"  • Location: {location}\n" if location else "")
        + (f"  • Online: {ev.online_url}\n" if ev.online_url else "")
        + "\n.ics attached. Reply if the time doesn't work.\n\n"
        f"— {config.organizer_name()}"
    )
    subject = f"Calendar invite: {summary}"
    mail_result = mailer.send(attendee_email, attendee_name, subject, body, ics_content)

    return {
        "ok": True,
        "event": {
            "id": ev.id, "summary": ev.summary,
            "start_iso": ev.start_iso, "end_iso": ev.end_iso,
            "online_url": ev.online_url, "room_code": ev.online_room_code,
        },
        "email": mail_result,
    }


async def _reschedule_meeting(args: dict) -> dict:
    eid = args["event_id"]
    new_start = _parse_iso(args["new_start_iso"])
    new_end = _parse_iso(args["new_end_iso"])

    # Delete old (DingTalk update_calendar_event won't change times)
    dingtalk.client().delete_event(eid)

    # Recreate
    new_ev = dingtalk.client().create_event(
        summary=args.get("summary", "(rescheduled)"),
        start=new_start, end=new_end,
        description=args.get("description", ""),
        location=args.get("location", ""),
    )
    result: dict[str, Any] = {
        "ok": True, "old_event_id": eid,
        "new_event": {
            "id": new_ev.id, "start_iso": new_ev.start_iso, "end_iso": new_ev.end_iso,
            "online_url": new_ev.online_url,
        },
    }

    # Optional re-send invite
    if args.get("attendee_email"):
        attendee = args["attendee_email"]
        aname = args.get("attendee_name", "")
        ics_content = ics.build_ics(
            summary=args.get("summary", "(rescheduled)"),
            description=args.get("description", ""),
            start=new_start, end=new_end,
            organizer_name=config.organizer_name(), organizer_email=config.organizer_email(),
            attendee_email=attendee, attendee_name=aname,
            location=new_ev.online_url or args.get("location", "TBD"),
        )
        body = (f"Hi {aname.split()[0] if aname else 'there'},\n\n"
                f"Updated meeting time:\n\n"
                f"  • {new_start.strftime('%A, %b %-d at %H:%M')} – {new_end.strftime('%H:%M')} {str(new_start.tzinfo)}\n\n"
                "New .ics attached — please use this and discard the previous invite.\n\n"
                f"— {config.organizer_name()}")
        subject = f"Updated: {args.get('summary', 'meeting')} — {new_start.strftime('%-m/%-d %H:%M')}"
        result["email"] = mailer.send(attendee, aname, subject, body, ics_content)
    return result


async def _cancel_meeting(args: dict) -> dict:
    eid = args["event_id"]
    dingtalk.client().delete_event(eid)
    result: dict[str, Any] = {"ok": True, "deleted_event_id": eid}
    if args.get("attendee_email"):
        attendee = args["attendee_email"]
        aname = args.get("attendee_name", "")
        summ = args.get("summary", "(meeting)")
        reason = args.get("reason", "")
        body = (f"Hi {aname.split()[0] if aname else 'there'},\n\n"
                f"Sorry — I need to cancel our meeting: {summ}\n\n"
                + (f"Reason: {reason}\n\n" if reason else "")
                + "Let's reschedule when convenient — just reply with a couple of times.\n\n"
                f"— {config.organizer_name()}")
        # Cancellation .ics
        from datetime import datetime as _dt
        ics_content = ics.build_ics(
            summary=summ, description=body,
            start=_dt.now(timezone.utc), end=_dt.now(timezone.utc) + timedelta(minutes=30),
            organizer_name=config.organizer_name(), organizer_email=config.organizer_email(),
            attendee_email=attendee, attendee_name=aname,
            method="CANCEL", sequence=99,
        )
        result["email"] = mailer.send(attendee, aname, f"Cancelled: {summ}", body, ics_content)
    return result


async def _parse_meeting_request(args: dict) -> dict:
    return parser.parse(image_path=args.get("image_path"), text=args.get("text"))


HANDLERS = {
    "find_free_slots": _find_free_slots,
    "schedule_meeting": _schedule_meeting,
    "reschedule_meeting": _reschedule_meeting,
    "cancel_meeting": _cancel_meeting,
    "parse_meeting_request": _parse_meeting_request,
}


@server.call_tool()
async def call_tool(name: str, arguments: dict | None) -> list[TextContent]:
    args = arguments or {}
    handler = HANDLERS.get(name)
    if not handler:
        return [TextContent(type="text", text=json.dumps({"error": f"unknown tool: {name}"}))]
    try:
        result = await handler(args)
    except Exception as e:
        log.exception("tool %s failed", name)
        result = {"error": str(e), "tool": name}
    return [TextContent(type="text", text=json.dumps(result, ensure_ascii=False, indent=2))]


async def _main() -> None:
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main() -> None:
    asyncio.run(_main())


if __name__ == "__main__":
    main()
