"""Tests for the hook server Unix domain socket protocol."""

import asyncio
import json
import os
import uuid
import pytest

from flow.hook_server import HookServer, HookEvent


class TestHookEvent:
    def test_from_dict_pre_tool_use(self):
        data = {"event": "pre_tool_use", "tool": "Edit", "file": "/tmp/app.py", "input": {"old_string": "x"}}
        event = HookEvent.from_dict(data)
        assert event.event == "pre_tool_use"
        assert event.tool == "Edit"
        assert event.file == "/tmp/app.py"

    def test_from_dict_post_tool_use(self):
        data = {"event": "post_tool_use", "tool": "Bash", "file": None, "input": {}, "response": "ok"}
        event = HookEvent.from_dict(data)
        assert event.event == "post_tool_use"
        assert event.response == "ok"

    def test_from_dict_missing_optional_fields(self):
        data = {"event": "pre_tool_use", "tool": "Read"}
        event = HookEvent.from_dict(data)
        assert event.file is None
        assert event.input == {}
        assert event.response is None


class TestHookServer:
    @pytest.fixture
    def socket_path(self):
        # Use /tmp directly to keep path short — macOS limits AF_UNIX to ~104 chars
        path = f"/tmp/test-flow-{uuid.uuid4().hex[:8]}.sock"
        yield path
        # Cleanup in case test didn't stop the server
        if os.path.exists(path):
            os.unlink(path)

    @pytest.mark.asyncio
    async def test_server_starts_and_stops(self, socket_path):
        events = []
        server = HookServer(socket_path, on_event=lambda e: events.append(e))
        await server.start()
        assert os.path.exists(socket_path)
        await server.stop()
        assert not os.path.exists(socket_path)

    @pytest.mark.asyncio
    async def test_receives_pre_tool_use_event(self, socket_path):
        events = []
        server = HookServer(socket_path, on_event=lambda e: events.append(e))
        await server.start()

        reader, writer = await asyncio.open_unix_connection(socket_path)
        msg = json.dumps({"event": "pre_tool_use", "tool": "Edit", "file": "/tmp/app.py"}) + "\n"
        writer.write(msg.encode())
        await writer.drain()

        response = await asyncio.wait_for(reader.readline(), timeout=2.0)
        data = json.loads(response)
        assert data["ack"] is True

        writer.close()
        await writer.wait_closed()
        await server.stop()

        assert len(events) == 1
        assert events[0].tool == "Edit"

    @pytest.mark.asyncio
    async def test_handles_malformed_json(self, socket_path):
        events = []
        server = HookServer(socket_path, on_event=lambda e: events.append(e))
        await server.start()

        reader, writer = await asyncio.open_unix_connection(socket_path)
        writer.write(b"not json\n")
        await writer.drain()

        response = await asyncio.wait_for(reader.readline(), timeout=2.0)
        data = json.loads(response)
        assert data.get("error") is not None

        writer.close()
        await writer.wait_closed()
        await server.stop()
        assert len(events) == 0

    @pytest.mark.asyncio
    async def test_cleans_up_stale_socket(self, socket_path):
        with open(socket_path, "w") as f:
            f.write("")

        events = []
        server = HookServer(socket_path, on_event=lambda e: events.append(e))
        await server.start()
        assert os.path.exists(socket_path)
        await server.stop()
