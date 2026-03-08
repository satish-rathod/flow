#!/bin/bash
# Claude Code PreToolUse hook — sends tool info to Flow via Unix socket.
# Fail-open: if Flow isn't running, exits 0 (allow).

SOCK="/tmp/flow-$(id -u).sock"

# If socket doesn't exist, Flow isn't running — allow
[ -S "$SOCK" ] || exit 0

# Build JSON from environment variables
JSON=$(python3 -c "
import json, os
print(json.dumps({
    'event': 'pre_tool_use',
    'tool': os.environ.get('CLAUDE_TOOL_NAME', ''),
    'file': os.environ.get('CLAUDE_FILE', ''),
    'input': json.loads(os.environ.get('CLAUDE_TOOL_INPUT', '{}')),
}))
" 2>/dev/null)

# Send to Flow, read response, timeout 3s
echo "$JSON" | nc -U -w 3 "$SOCK" > /dev/null 2>&1

# Always allow — SDK handles permissions via can_use_tool callback
exit 0
