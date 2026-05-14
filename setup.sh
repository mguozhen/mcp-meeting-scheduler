#!/usr/bin/env bash
# setup.sh — interactive wizard for mcp-meeting-scheduler
#
# Prompts for required env values, writes ~/.config/meeting-scheduler/config.json,
# verifies the DingTalk webhook works, and prints the JSON snippet to drop into
# Claude Desktop / Claude Code MCP config.

set -e

CONF_DIR="$HOME/.config/meeting-scheduler"
CONF_FILE="$CONF_DIR/config.json"
mkdir -p "$CONF_DIR"

echo "═══════════════════════════════════════════════════════"
echo "  mcp-meeting-scheduler setup"
echo "═══════════════════════════════════════════════════════"
echo

if [ -f "$CONF_FILE" ]; then
  echo "✓ existing config: $CONF_FILE"
  read -r -p "  overwrite? [y/N] " ans
  [ "$ans" != "y" ] && [ "$ans" != "Y" ] && { echo "  keeping existing config — exiting."; exit 0; }
fi

read -r -p "1/5  DingTalk Calendar MCP URL (https://mcp-gw.dingtalk.com/server/...?key=...): " DT_URL
[ -z "$DT_URL" ] && { echo "✗ required" >&2; exit 1; }

read -r -p "2/5  SMTP user (e.g. you@gmail.com): " SMTP_USER
read -r -s -p "3/5  SMTP password / Gmail app password (input hidden): " SMTP_PASS
echo
read -r -p "4/5  Your display name (organizer in invites): " ORG_NAME
read -r -p "5/5  OpenAI-compatible API key (optional, for screenshot parsing): " OPENAI_KEY

cat > "$CONF_FILE" <<EOF
{
  "DINGTALK_CALENDAR_MCP_URL": "$DT_URL",
  "SMTP_HOST": "smtp.gmail.com",
  "SMTP_PORT": "587",
  "SMTP_USER": "$SMTP_USER",
  "SMTP_PASS": "$SMTP_PASS",
  "ORGANIZER_NAME": "$ORG_NAME",
  "OPENAI_API_KEY": "$OPENAI_KEY"
}
EOF

chmod 600 "$CONF_FILE"
echo
echo "✓ wrote $CONF_FILE (chmod 600)"
echo

# Smoke test the DingTalk webhook
echo "→ verifying DingTalk webhook ..."
python3 <<PY
import json, sys, uuid, urllib.request
url = "$DT_URL"
body = json.dumps({"jsonrpc":"2.0","id":str(uuid.uuid4()),"method":"tools/list"}).encode()
req = urllib.request.Request(url, data=body, headers={
  "Content-Type":"application/json","Accept":"application/json, text/event-stream"})
try:
  with urllib.request.urlopen(req, timeout=10) as r:
    txt = r.read().decode()
  if "list_calendar_events" in txt or "create_calendar_event" in txt:
    print("  ✓ DingTalk gateway reachable, calendar tools present")
  else:
    print("  ⚠ unexpected response:", txt[:200])
    sys.exit(1)
except Exception as e:
  print(f"  ✗ DingTalk URL failed: {e}")
  sys.exit(1)
PY

echo
echo "═══════════════════════════════════════════════════════"
echo "  Drop this into Claude Desktop's claude_desktop_config.json"
echo "  (or Claude Code's MCP config):"
echo "═══════════════════════════════════════════════════════"
cat <<JSON
{
  "mcpServers": {
    "meeting-scheduler": {
      "command": "$(command -v meeting-scheduler-mcp || echo 'meeting-scheduler-mcp')"
    }
  }
}
JSON
echo
echo "Done. Restart your MCP client and try:"
echo "  → \"find my next 3 free 1h slots in Bay Area afternoons\""
echo "  → \"schedule a meeting with x@y.com for Tue 14:00 PT, topic = product review\""
