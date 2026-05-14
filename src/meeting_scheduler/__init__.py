"""mcp-meeting-scheduler: MCP server for AI-driven calendar scheduling.

Tools exposed:
  find_free_slots(date_range, duration_min, preferred_window_local)
  schedule_meeting(summary, start_iso, end_iso, attendee_email, ...)
  reschedule_meeting(event_id, new_start_iso, new_end_iso)
  cancel_meeting(event_id, [send_cancel_email])
  parse_meeting_request(image_path | text)

Calendar backends: DingTalk (v1, via MCP webhook URL).
Email backend: SMTP (any provider).
LLM backend: OpenAI-compatible (flatkey, OpenAI, etc.) for image parsing.
"""
__version__ = "0.1.0"
