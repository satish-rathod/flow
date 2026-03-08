#!/bin/bash
# Claude Code PostToolUse hook — sends tool result to Flow via Unix socket.
# Fire-and-forget: if Flow isn't running, exits silently.

SOCK="/tmp/flow-$(id -u).sock"

[ -S "$SOCK" ] || exit 0

JSON=$(python3 -c "
import json, os
print(json.dumps({
    'event': 'post_tool_use',
    'tool': os.environ.get('CLAUDE_TOOL_NAME', ''),
    'file': os.environ.get('CLAUDE_FILE', ''),
    'input': json.loads(os.environ.get('CLAUDE_TOOL_INPUT', '{}')),
    'response': os.environ.get('CLAUDE_TOOL_RESPONSE', '')[:500],
}))
" 2>/dev/null)

echo "$JSON" | nc -U -w 3 "$SOCK" > /dev/null 2>&1
exit 0
