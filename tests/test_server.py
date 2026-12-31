import asyncio
from importlib.metadata import version

import pytest
from mcp.client.client import Client

from chess_analysis_mcp.server import Settings, create_server

START = "startpos"
MATED = ["f3", "e5", "g4", "Qh4"]


def call(settings, tool, **arguments):
    async def run():
        async with Client(create_server(settings)) as client:
            return await client.call_tool(tool, arguments)

    return asyncio.run(run())


def answer(settings, tool, **arguments):
    result = call(settings, tool, **arguments)
    assert not result.is_error, result.content[0].text
    return result.structured_content, result.content[0].text


def refusal(settings, tool, **arguments):
    result = call(settings, tool, **arguments)
    assert result.is_error
    return result.content[0].text


@pytest.fixture
def engine(fake):
    return fake()


@pytest.fixture
def settings(engine):
    return Settings(engine=engine.path)


def test_offers_the_tools_as_read_only_with_schemas_and_without_dangerous_settings(settings):
    async def run():
        async with Client(create_server(settings)) as client:
            return (await client.list_tools()).tools

    tools = {tool.name: tool for tool in asyncio.run(run())}
    assert set(tools) == {"analyse", "compare_moves", "play_moves", "how_hard", "engine_info"}
    for tool in tools.values():
        assert tool.annotations.read_only_hint is True
        assert tool.annotations.open_world_hint is False
        assert tool.output_schema["type"] == "object"
        assert tool.input_schema["additionalProperties"] is False
        assert all("description" in field for field in tool.input_schema["properties"].values())
        for schema in [tool.output_schema, *tool.output_schema.get("$defs", {}).values()]:
            for name, field in schema["properties"].items():
                assert "description" in field, (tool.name, name)
        assert "\n        " not in tool.description  # not the indentation of the source
    names = {name for tool in tools.values() for name in tool.input_schema["properties"]}
    assert names == {"position", "played", "moves", "move", "depth", "time_ms", "lines"}


def test_analyse_answers_in_data_and_words(settings):
    pawn = (
        "pawn {} attacks nothing and guards nothing. It is attacked by nothing and guarded by nothing. "
        "Attacked and not guarded now: nothing."
    )
    data, text = answer(settings, "analyse", position=START, depth=3)
    assert data == {
        "side_to_move": "White",
        "game_over": None,
        "draw_claim": None,
        "lines_requested": 1,
        "lines": [
            {
                "centipawns": 33,
                "mate_in": None,
                "win_percent": 53.0,
                "verdict": "White is better by 0.3 pawns",
                "moves": ["c4", "c5"],
                "moves_uci": ["c2c4", "c7c5"],
                "depth": 3,
                "after_move": pawn.format("c4"),
                "after_reply": pawn.format("c5"),
            }
        ],
        "depth": 3,
        "stopped_early": False,
        "engine": "Stockfish Fake",
    }
    assert text == (
        "White to move. Stockfish Fake, depth 3. Numbers are for White.\n"
        "1. White is better by 0.3 pawns (+33 centipawns, 53.0% win chance): 1. c4 c5\n"
        f"   After c4: {pawn.format('c4')}\n"
        f"   After the reply c5: {pawn.format('c5')}"
    )


def test_depth_is_16_unless_the_user_allows_less(engine):
    answer(Settings(engine=engine.path), "analyse", position=START)
    answer(Settings(engine=engine.path, max_depth=12), "analyse", position=START)
    assert [line for line in engine.commands if line.startswith("go")] == ["go depth 16", "go depth 12"]


def test_a_time_limit_says_that_it_ended_the_search(fake):
    settings = Settings(engine=fake("endless").path)
    data, text = answer(settings, "analyse", position=START, time_ms=200)
    assert (data["depth"], data["stopped_early"]) == (2, True)
    assert "The time limit ended the search." in text


def test_the_longest_time_also_ends_a_search_by_depth(fake):
    settings = Settings(engine=fake("endless").path, max_time_ms=200)
    data, _ = answer(settings, "analyse", position=START, depth=20)
    assert (data["depth"], data["stopped_early"]) == (2, True)


@pytest.mark.parametrize("tool, extra", [("analyse", {}), ("compare_moves", {"moves": ["e4"]})])
def test_a_finished_game_needs_no_engine(settings, engine, tool, extra):
    data, text = answer(settings, tool, position=START, played=MATED, **extra)
    assert data["game_over"] == "checkmate"
    assert data["engine"] is None
    assert text == "The game is over: checkmate, Black has won."
    data, text = answer(settings, tool, position="7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", **extra)
    assert data["game_over"] == "stalemate"
    assert text == "The game is over: draw by stalemate."
    assert engine.pids == []


def test_play_moves_shows_the_board_without_an_engine(settings, engine):
    moves = ["e2e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6", "Qxf7#"]
    data, text = answer(settings, "play_moves", position=START, moves=moves)
    assert data["moves"] == ["e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6", "Qxf7#"]
    assert data["moves_uci"][-1] == "h5f7"
    assert data["fen"] == "r1bqkb1r/pppp1Qpp/2n2n2/4p3/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 0 4"
    assert data["side_to_move"] == "Black"
    assert data["check"] is True
    assert data["game_over"] == "checkmate"
    assert data["illegal_move"] is None
    assert data["white"][:2] == ["Ke1", "Qf7"]
    assert "The game is over: checkmate, White has won." in text
    assert "Black: Ke8, Qd8" in text
    assert engine.pids == []


def test_play_moves_says_what_attacks_and_guards_each_piece(settings):
    fen = "4r1k1/8/8/8/3p4/4N3/2P5/4K3 w - - 0 1"
    data, text = answer(settings, "play_moves", position=fen)
    assert len(data["contacts"]) == 6
    knight = {"side": "White", "piece": "Ne3", "attacked_by": ["Re8", "pawn d4"], "guarded_by": [], "pinned": True}
    assert knight in data["contacts"]
    assert "White's Ne3 is attacked by Re8, pawn d4 and guarded by nothing. It is pinned to its king." in text
    assert "Not attacked and not guarded: Black's Re8, pawn d4." in text
    assert "Ke1 is" not in text


def test_the_contacts_are_those_after_the_moves(settings):
    data, _ = answer(settings, "play_moves", position=START, moves=["e4", "d5"])
    [pawn] = [contact for contact in data["contacts"] if contact["piece"] == "pawn d5"]
    assert (pawn["attacked_by"], pawn["guarded_by"]) == (["pawn e4"], ["Qd8"])


def test_the_model_is_told_to_look_attackers_up(settings):
    async def run():
        async with Client(create_server(settings)) as client:
            return client.instructions, {t.name: t.description for t in (await client.list_tools()).tools}

    instructions, tools = asyncio.run(run())
    assert "attacks or guards" in instructions
    assert "attacks and guards" in tools["play_moves"]


def test_the_model_is_told_how_to_read_the_answers(settings):
    """Models made these mistakes in real chats, or are likely to."""

    async def run():
        async with Client(create_server(settings)) as client:
            return client.instructions, {t.name: t.description for t in (await client.list_tools()).tools}

    instructions, tools = asyncio.run(run())
    assert "after_move" in instructions
    assert "not a count of material" in tools["analyse"] and "not what happened in the game" in tools["analyse"]
    assert "position before the move" in tools["compare_moves"]
    assert "does not mean that the move is bad" in tools["how_hard"]
    assert sum(map(len, [instructions, *tools.values()])) < 2500  # all of it takes up room in every chat


def test_play_moves_stops_before_an_illegal_move(settings):
    data, text = answer(settings, "play_moves", position=START, moves=["e4", "e5", "Nf6", "d4"])
    assert data["moves"] == ["e4", "e5"]
    assert data["illegal_move"]["number"] == 3
    assert data["illegal_move"]["move"] == "Nf6"
    assert data["illegal_move"]["reason"] == "`Nf6` is not legal: it is White's move, not Black's."
    assert text.startswith("Move 3 is not possible: `Nf6` is not legal: it is White's move, not Black's.")
    assert "position before it" in text


def test_play_moves_reports_a_draw_that_can_be_claimed(settings):
    data, text = answer(settings, "play_moves", position=START, moves=["Nf3", "Nf6", "Ng1", "Ng8"] * 2)
    assert (data["game_over"], data["draw_claim"]) == (None, "threefold repetition")
    assert "A draw can be claimed: threefold repetition." in text


def test_how_hard_always_uses_one_thread(engine):
    async def run():
        async with Client(create_server(Settings(engine=engine.path, threads=2))) as client:
            await client.call_tool("how_hard", {"position": START, "move": "c4"})
            await client.call_tool("analyse", {"position": START, "depth": 3})

    asyncio.run(run())
    threads, used = None, []
    for line in engine.commands:
        if line.startswith("setoption name Threads"):
            threads = line.split()[-1]
        if line.startswith("go"):
            used.append((line, threads))
    assert used == [("go depth 12", "1"), ("go depth 12", "1"), ("go depth 3", "2")]


def test_how_hard_on_a_finished_game_needs_no_engine(settings, engine):
    data, text = answer(settings, "how_hard", position=START, played=MATED, move="e4")
    assert (data["game_over"], data["result"], data["engine"]) == ("checkmate", None, None)
    assert text == "The game is over: checkmate, Black has won."
    assert engine.pids == []


def test_how_hard_gives_no_rating_from_an_unfinished_search(fake):
    settings = Settings(engine=fake("endless").path, max_time_ms=200)
    assert "before depth 12" in refusal(settings, "how_hard", position=START, move="e4")


@pytest.mark.parametrize("move", ["c4", "d4", "e4"])
def test_how_hard_gives_no_rating_if_its_searches_disagree(fake, move):
    data, text = answer(Settings(engine=fake("undecided").path), "how_hard", position=START, move=move)
    assert (data["result"], data["settled_at_depth"], data["lead"]) == ("not rated", None, None)
    assert "two searches ended with different best moves" in text
    assert data["explanation"] in text  # some programs show a model only the data


def test_the_loss_is_also_in_words_in_the_data(settings):
    data, text = answer(settings, "compare_moves", position=START, moves=["c4"], depth=3)
    assert [move["loss"] for move in data["moves"]] == ["loses nothing"]
    assert data["best_move"]["loss"] == "loses nothing"
    assert "loses nothing" in text


def test_engine_info(settings):
    data, text = answer(settings, "engine_info")
    assert data == {
        "engine": "Stockfish Fake",
        "server_version": version("chess-analysis-mcp"),
        "threads": 1,
        "memory_mb": 64,
        "default_depth": 16,
        "max_depth": 25,
        "max_time_ms": 30000,
        "max_lines": 5,
        "repeatable": True,
    }
    assert "Stockfish Fake" in text
    assert str(settings.engine) not in text


@pytest.mark.parametrize(
    "tool, arguments, words",
    [
        ("analyse", {"position": START, "depth": 0}, "depth"),
        ("analyse", {"position": START, "depth": 26}, "depth: Input should be less than or equal to 25"),
        ("analyse", {"position": START, "depth": 10**30}, "depth"),
        ("analyse", {"position": START, "depth": "deep"}, "depth"),
        ("analyse", {"position": START, "depth": True}, "depth: Value error, a number is needed"),
        ("analyse", {"position": START, "lines": True}, "lines: Value error, a number is needed"),
        ("analyse", {"position": START, "time_ms": 30001}, "time_ms"),
        ("analyse", {"position": START, "time_ms": -1}, "time_ms"),
        ("analyse", {"position": START, "depth": 5, "time_ms": 100}, "either depth or time_ms"),
        ("analyse", {"position": START, "lines": 6}, "lines"),
        ("analyse", {}, "position: Field required"),
        ("analyse", {"position": "x" * 1_000_000}, "position"),
        ("analyse", {"position": "8/8/8/8/8/8/8/8 w - - 0 1"}, "no pieces on the board"),
        ("analyse", {"position": START, "played": ["e4"] * 100_000}, "played"),
        ("analyse", {"position": START, "played": ["e4", "x" * 100_000]}, "played"),
        ("analyse", {"position": START, "played": ["e4", "e4"]}, "Move 2 of 2"),
        ("analyse", {"position": START, "played": "[" * 100_000}, ""),
        ("analyse", {"position": None}, "position"),
        ("analyse", {"position": START, "elo": 1300}, "elo is not an option of analyse"),
        ("analyse", {"position": START, "engine": "/bin/sh"}, "engine is not an option of analyse"),
        ("analyse", {"position": START, "options": {"Debug Log File": "x"}}, "options is not an option"),
        ("compare_moves", {"position": START, "moves": []}, "moves"),
        ("compare_moves", {"position": START, "moves": ["a3", "b3", "c3", "d3", "e3", "f3"]}, "moves"),
        ("compare_moves", {"position": START, "moves": ["e4", "Nf6"]}, "it is White's move"),
        ("how_hard", {"position": START, "move": "Nf6"}, "it is White's move"),
        ("how_hard", {"position": START}, "move: Field required"),
        ("play_moves", {"position": "nonsense", "moves": []}, "not a FEN"),
        ("no_such_tool", {}, "Unknown tool"),
    ],
)
def test_bad_input_is_refused_and_never_reaches_the_engine(settings, engine, tool, arguments, words):
    text = refusal(settings, tool, **arguments)
    assert words in text
    assert len(text) < 500
    assert "Traceback" not in text
    assert engine.pids == []


def test_without_stockfish_the_board_still_works(monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert answer(Settings(), "play_moves", position=START, moves=["e4"])
    assert "chess-analysis-mcp --install-stockfish" in refusal(Settings(), "analyse", position=START)


def test_the_answers_say_what_a_move_and_its_reply_change_on_the_board(settings):
    data, text = answer(settings, "compare_moves", position=START, moves=["c4"], depth=3)
    [move] = data["moves"]
    assert move["after_move"].startswith("pawn c4 attacks nothing and guards nothing.")
    assert move["best_reply"] == "c5" and move["after_reply"].startswith("pawn c5 attacks nothing")
    assert move["after_move"] in text
    data, text = answer(settings, "analyse", position=START, depth=3)
    [line] = data["lines"]
    assert " attacks " in line["after_move"] and line["after_move"] in text
