# mcp-meeting-scheduler

MCP server that lets any AI agent (Claude Desktop, Claude Code, Cursor, OpenAI Agents) schedule meetings end-to-end:

- 🗓 **DingTalk Calendar** — pull busy intervals, create events, get auto-generated meeting URLs
- ✉️ **SMTP** — send proper `.ics` calendar invites to attendees
- 🖼 **Vision** — parse WeChat / Slack screenshots into structured meeting intent (optional)

## Tools exposed

| Tool | What it does |
|---|---|
| `find_free_slots` | Returns 3+ free slot candidates within a date range, respecting your preferred working window |
| `schedule_meeting` | Creates a DingTalk event + sends `.ics` to attendee email in one call |
| `reschedule_meeting` | Moves an existing event (delete + recreate, since DingTalk update doesn't support time changes) |
| `cancel_meeting` | Deletes the DingTalk event, optionally emails a cancellation notice |
| `parse_meeting_request` | LLM-extracts contact / time / intent from an image or text |

## Install

```bash
pip install mcp-meeting-scheduler
```

Then add to your MCP client. Claude Desktop (`~/Library/Application Support/Claude/claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "meeting-scheduler": {
      "command": "meeting-scheduler-mcp",
      "env": {
        "DINGTALK_CALENDAR_MCP_URL": "https://mcp-gw.dingtalk.com/server/<your-id>?key=<your-key>",
        "SMTP_HOST": "smtp.gmail.com",
        "SMTP_PORT": "587",
        "SMTP_USER": "you@example.com",
        "SMTP_PASS": "your-app-password",
        "OPENAI_API_KEY": "sk-..."
      }
    }
  }
}
```

## Get your DingTalk MCP URL

1. Go to https://mcp.dingtalk.com → 创建 MCP Server → 选「日程」
2. Copy the webhook URL (already includes auth `?key=...`)

## Roadmap

- v1.0 — DingTalk + SMTP (this release)
- v1.1 — Google Calendar adapter
- v1.2 — Outlook / Microsoft 365
- v1.3 — Lark / Feishu Calendar

## License

MIT
