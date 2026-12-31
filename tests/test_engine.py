import asyncio

import chess
import pytest
from conftest import alive, wait_until
from mcp.server.mcpserver.exceptions import ToolError

from chess_analysis_mcp import engine as engine_module
from chess_analysis_mcp.engine import Engine, Search, settled_at

BOARD = chess.Board()


def ask(path, *questions, **settings):
    """Ask one engine several questions, one after the other, and close it."""

    async def run():
        engine = Engine(lambda: path, **settings)
        try:
            return [await engine.search(BOARD, **question) for question in questions]
        finally:
            await engine.close()

    return asyncio.run(run())


def test_ignores_provisional_scores(fake):
    [found] = ask(fake().path, {"depth": 3, "seconds": 5})
    assert found.depth == 3
    assert found.lines[0]["score"].relative.score() == 33
    assert not found.stopped_early
    assert [move.uci() for move in found.best_moves.values()] == ["e2e4", "d2d4", "c2c4"]


def test_a_finished_depth_is_not_changed_by_later_reports():
    """In long searches Stockfish repeats the lines of the last depth, in a new order, while it works on the next."""
    e4, d4, c4 = (chess.Move.from_uci(uci) for uci in ("e2e4", "d2d4", "c2c4"))
    score = chess.engine.PovScore(chess.engine.Cp(10), chess.WHITE)
    search = Search(expected=2)
    for depth, multipv, move in [(5, 1, e4), (5, 2, d4), (6, 1, c4), (5, 2, e4)]:
        search.add({"depth": depth, "multipv": multipv, "pv": [move], "score": score})
    assert search.depth == 5
    assert [info["pv"][0] for info in search.lines] == [e4, d4]
    assert search.best_moves == {5: e4}


def test_clears_the_memory_before_every_question(fake):
    engine = fake()
    ask(engine.path, {"depth": 3, "seconds": 5}, {"depth": 3, "seconds": 5})
    kept = [line for line in engine.commands if line == "ucinewgame" or line.startswith("go")]
    assert kept == ["ucinewgame", "go depth 3", "ucinewgame", "go depth 3"]


def test_settled_is_the_first_depth_from_which_a_move_stays_the_best():
    e4, d4 = chess.Move.from_uci("e2e4"), chess.Move.from_uci("d2d4")
    assert settled_at({1: e4, 2: e4, 3: e4}, e4) == 1
    assert settled_at({1: e4, 2: d4, 3: e4, 4: e4}, e4) == 3
    assert settled_at({1: e4, 2: e4, 3: d4}, e4) is None
    assert settled_at({1: e4, 2: e4, 3: d4}, d4) == 3


def test_sends_only_the_settings_it_should(fake):
    engine = fake()
    ask(engine.path, {"depth": 3, "seconds": 5}, threads=2, memory_mb=32)
    options = {line for line in engine.commands if line.startswith("setoption")}
    assert options == {"setoption name Threads value 2", "setoption name Hash value 32"}


def test_at_the_time_limit_it_returns_the_last_finished_depth(fake):
    engine = fake("endless")
    [found] = ask(engine.path, {"depth": 20, "seconds": 0.2})
    assert found.stopped_early
    assert found.depth == 2  # neither the bound before the stop nor the unfinished depth 3 after it
    assert found.lines[0]["score"].relative.score() == 22


def test_a_crash_fails_one_question_and_the_next_starts_a_new_engine(fake):
    engine = fake("crash")

    async def run():
        kept = Engine(lambda: engine.path)
        for _ in range(2):
            with pytest.raises(ToolError, match="Stockfish stopped unexpectedly.*Ask again"):
                await kept.search(BOARD, depth=3, seconds=5)
        await kept.close()

    asyncio.run(run())
    assert len(engine.pids) == 2
    assert not any(alive(pid) for pid in engine.pids)


def test_an_engine_that_died_between_questions_is_replaced(fake):
    engine = fake()

    async def run():
        kept = Engine(lambda: engine.path)
        await kept.search(BOARD, depth=3, seconds=5)
        kept._transport.kill()
        await asyncio.sleep(0.2)
        found = await kept.search(BOARD, depth=3, seconds=5)
        await kept.close()
        return found

    assert asyncio.run(run()).depth == 3
    assert len(engine.pids) == 2


def test_cancelling_stops_the_search_and_leaves_the_engine_usable(fake):
    engine = fake("endless")

    async def run():
        kept = Engine(lambda: engine.path)
        question = asyncio.create_task(kept.search(BOARD, depth=20, seconds=30))
        while not any(line.startswith("go") for line in engine.commands):
            await asyncio.sleep(0.02)
        waiting = asyncio.create_task(kept.search(BOARD, depth=20, seconds=0.2))
        question.cancel()
        with pytest.raises(asyncio.CancelledError):
            await question
        assert (await waiting).depth == 2
        await kept.close()

    asyncio.run(run())
    first, second = [i for i, line in enumerate(engine.commands) if line.startswith("go")]
    assert "stop" in engine.commands[first:second]
    assert len(engine.pids) == 1


def test_cancelling_while_the_engine_starts_does_not_keep_a_half_started_one(fake):
    engine = fake("slow start")

    async def run():
        kept = Engine(lambda: engine.path)
        question = asyncio.create_task(kept.search(BOARD, depth=3, seconds=5))
        while "uci" not in engine.commands:
            await asyncio.sleep(0.02)
        question.cancel()
        with pytest.raises(asyncio.CancelledError):
            await question
        assert (await kept.search(BOARD, depth=3, seconds=5)).depth == 3
        await kept.close()

    asyncio.run(run())
    assert len(engine.pids) == 2
    assert wait_until(lambda: not any(alive(pid) for pid in engine.pids))


def test_one_search_at_a_time(fake):
    engine = fake()

    async def run():
        kept = Engine(lambda: engine.path)
        await asyncio.gather(*(kept.search(BOARD, depth=3, seconds=5) for _ in range(5)))
        await kept.close()

    asyncio.run(run())
    assert len(engine.pids) == 1
    assert "stop" not in engine.commands


@pytest.mark.parametrize("mode", ["silent", "deaf"])
def test_an_engine_that_does_not_answer_is_ended(fake, monkeypatch, mode):
    monkeypatch.setattr(engine_module, "PATIENCE", 0.5)
    engine = fake(mode)

    async def run():
        kept = Engine(lambda: engine.path)
        for _ in range(2):  # the deaf engine answers once, but never stops
            await kept.search(BOARD, depth=20, seconds=0.1)

    with pytest.raises(ToolError, match="did not answer"):
        asyncio.run(run())
    assert wait_until(lambda: not any(alive(pid) for pid in engine.pids))


def test_waits_longer_for_an_engine_with_much_memory(fake, monkeypatch):
    monkeypatch.setattr(engine_module, "PATIENCE", 0.1)
    monkeypatch.setattr(engine_module, "PATIENCE_PER_MB", 0.01)
    engine = fake("slow start")  # takes 0.3 s
    with pytest.raises(ToolError, match="did not answer"):
        ask(engine.path, {"depth": 3, "seconds": 0.1}, memory_mb=1)
    [found] = ask(engine.path, {"depth": 3, "seconds": 0.1}, memory_mb=1000)
    assert found.depth == 3


def test_an_engine_that_cannot_start_says_so(tmp_path):
    program = tmp_path / "stockfish"
    program.write_text("not a program")
    program.chmod(0o755)
    with pytest.raises(ToolError, match="could not be started"):
        ask(program, {"depth": 3, "seconds": 5})


def test_no_process_before_the_first_question(fake):
    engine = fake()
    ask(engine.path)
    assert engine.pids == []
