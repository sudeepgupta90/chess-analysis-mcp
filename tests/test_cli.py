"""Run the server as a client does: as a process of its own, talking over standard input and output."""

import asyncio
import json
import os
import signal
import subprocess
import sys

import anyio
import pytest
from conftest import alive, wait_until
from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters

from chess_analysis_mcp import cli
from chess_analysis_mcp.server import Settings

COMMAND = [sys.executable, "-m", "chess_analysis_mcp"]
HELLO = {
    "jsonrpc": "2.0",
    "id": 0,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
}
READY = {"jsonrpc": "2.0", "method": "notifications/initialized"}


def tool_call(number, tool, **arguments):
    return {"jsonrpc": "2.0", "id": number, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}


class Raw:
    """The server and its bare standard input and output, without any client library."""

    def __init__(self, engine, *options):
        self.process = subprocess.Popen(
            [*COMMAND, "--engine", str(engine.path), *options],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )  # fmt: skip
        self.send(HELLO)
        assert self.receive()["id"] == 0
        self.send(READY)

    def send(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def receive(self):
        return json.loads(self.process.stdout.readline())

    def finish(self):
        """Close its input, as a client does to end it. Returns what was left on its output."""
        output, _ = self.process.communicate(timeout=10)
        return output


@pytest.fixture
def raw(fake):
    started = []

    def start(mode, *options):
        engine = fake(mode)
        started.append(Raw(engine, *options))
        return started[-1], engine

    yield start
    for server in started:
        if server.process.poll() is None:
            server.process.kill()
        server.process.communicate()


def test_reads_its_settings_from_the_command_line(monkeypatch, tmp_path):
    served = []

    class Server:
        def __init__(self, settings):
            self.settings = settings

        def run(self):
            served.append(self.settings)

    monkeypatch.setattr(cli, "create_server", Server)
    cli.main([])
    numbers = "--threads 2 --memory-mb 128 --max-depth 20 --max-time-ms 5000"
    cli.main(["--engine", str(tmp_path), *numbers.split()])
    assert served == [Settings(), Settings(tmp_path, 2, 128, 20, 5000)]


@pytest.mark.parametrize("option", ["--threads", "--memory-mb", "--max-depth", "--max-time-ms"])
@pytest.mark.parametrize("value", ["0", "-1", "many", "99999999999"])
def test_refuses_senseless_settings(option, value, capsys):
    with pytest.raises(SystemExit):
        cli.main([option, value])
    assert option in capsys.readouterr().err


def test_installs_stockfish_only_when_asked(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(cli, "install_stockfish", lambda: tmp_path / "stockfish")
    cli.main(["--install-stockfish"])
    assert str(tmp_path / "stockfish") in capsys.readouterr().out


def test_a_real_client_session(fake):
    engine = fake()
    server = StdioServerParameters(command=COMMAND[0], args=[*COMMAND[1:], "--engine", str(engine.path)])

    async def run():
        async with Client(server) as client:
            assert len((await client.list_tools()).tools) == 5
            assert engine.pids == []  # nothing is started before the first question
            for _ in range(2):
                found = await client.call_tool("analyse", {"position": "startpos", "depth": 3})
                assert found.structured_content["lines"][0]["moves"] == ["c4", "c5"]
            refused = await client.call_tool("analyse", {"position": "startpos", "depth": 99})
            assert refused.is_error
            assert not (await client.call_tool("play_moves", {"position": "startpos"})).is_error

    asyncio.run(run())
    assert len(engine.pids) == 1
    assert wait_until(lambda: not alive(engine.pids[0]))


def test_only_protocol_messages_reach_standard_output(raw):
    server, engine = raw("crash")
    server.send(tool_call(1, "analyse", position="startpos", depth=3))
    assert server.receive()["result"]["isError"] is True
    server.process.stdin.write("this is not JSON\n\n")
    server.send(tool_call(2, "analyse", position="startpos", depth="x"))
    server.send(tool_call(3, "play_moves", position="startpos"))
    answers = []
    while 3 not in answers:
        message = server.receive()  # fails if a line is not JSON
        assert message["jsonrpc"] == "2.0"
        answers.append(message["id"])
    assert all(json.loads(line)["jsonrpc"] == "2.0" for line in server.finish().splitlines())
    assert not any(alive(pid) for pid in engine.pids)


def test_a_client_that_cancels_stops_the_search(raw):
    server, engine = raw("endless")
    server.send(tool_call(1, "analyse", position="startpos", depth=25))
    assert wait_until(lambda: "go depth 25" in engine.commands)
    server.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
    assert wait_until(lambda: "stop" in engine.commands)
    server.send(tool_call(2, "analyse", position="startpos", time_ms=100))
    answer = server.receive()
    while answer["id"] != 2:
        answer = server.receive()
    assert answer["result"]["structuredContent"]["depth"] == 2
    assert len(engine.pids) == 1
    server.finish()
    assert wait_until(lambda: not alive(engine.pids[0]))


def test_a_client_that_gives_up_waiting_stops_the_search(fake):
    engine = fake("endless")
    server = StdioServerParameters(command=COMMAND[0], args=[*COMMAND[1:], "--engine", str(engine.path)])

    async def run():
        async with Client(server) as client:
            with anyio.move_on_after(1):
                await client.call_tool("analyse", {"position": "startpos", "depth": 25})
            await asyncio.sleep(0.3)
            assert "stop" in engine.commands

    asyncio.run(run())
    assert wait_until(lambda: not alive(engine.pids[0]))


@pytest.mark.parametrize("mode", ["endless", "stuck"])
def test_no_engine_is_left_when_the_client_leaves_during_a_search(raw, mode):
    server, engine = raw(mode)
    server.send(tool_call(1, "analyse", position="startpos", depth=25))
    assert wait_until(lambda: "go depth 25" in engine.commands)
    server.finish()
    assert server.process.returncode == 0
    assert wait_until(lambda: not alive(engine.pids[0]))


@pytest.mark.skipif(os.name == "nt", reason="Windows has no such signals")
@pytest.mark.parametrize("sent", [signal.SIGTERM, signal.SIGINT, signal.SIGKILL])
def test_no_engine_is_left_when_the_server_is_ended(raw, sent):
    server, engine = raw("endless")
    server.send(tool_call(1, "analyse", position="startpos", depth=25))
    assert wait_until(lambda: "go depth 25" in engine.commands)
    server.process.send_signal(sent)
    server.process.wait(timeout=5)
    assert wait_until(lambda: not alive(engine.pids[0]))


def test_hostile_input_does_not_end_the_server(raw):
    server, engine = raw("normal")
    fens = ["x" * 3_000_000, "\x00", "8/8/8/8/8/8/8/8 w - - 0 1", "startpos\nquit", "\ud800", "é" * 50, "[" * 5000]
    for number, fen in enumerate(fens, 1):
        server.send(tool_call(number, "analyse", position=fen, depth=3))
        answer = server.receive()
        assert "error" in answer or answer["result"]["isError"], fen[:20]
    server.send(tool_call(99, "analyse", position="startpos", depth=3))
    answer = server.receive()
    assert answer["id"] == 99 and not answer["result"]["isError"]
    assert "quit" not in engine.commands
