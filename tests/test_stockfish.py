"""Questions with known answers, put to a real Stockfish."""

import asyncio
import math
import os
import random
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import chess
import pytest
from conftest import alive, wait_until
from mcp.client.client import Client
from mcp.client.stdio import StdioServerParameters
from test_cli import Raw, tool_call

from chess_analysis_mcp.server import Settings, create_server

pytestmark = pytest.mark.engine
START = "startpos"


def ask(stockfish, *questions):
    """Put several questions to one server, one after the other."""

    async def run():
        found = []
        async with Client(create_server(Settings(engine=stockfish))) as client:
            for tool, arguments in questions:
                result = await client.call_tool(tool, arguments)
                assert not result.is_error, result.content[0].text
                found.append(result.structured_content)
        return found

    return asyncio.run(run())


def both_colours(fen, uci):
    """The position, and the same with the colours exchanged."""
    mirrored = uci and uci.translate(str.maketrans("12345678", "87654321"))
    return [(fen, uci), (chess.Board(fen).mirror().fen(), mirrored)]


KNOWN = {
    "mate for": ("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", "a1a8", {"mate_in": 1, "win_percent": 100.0}),
    "mate in two": ("7k/8/8/8/8/8/R7/1R5K w - - 0 1", None, {"mate_in": 2}),
    "mate against": ("8/8/8/8/8/1k6/8/K6r w - - 0 1", None, {"game_over": "checkmate"}),
    "mated in one": ("7r/8/8/8/8/1k6/8/K7 w - - 0 1", "a1b1", {"mate_in": -1, "win_percent": 0.0}),
    "stalemate": ("8/8/8/8/8/1q6/8/K1k5 w - - 0 1", None, {"game_over": "stalemate"}),
    "promotion": ("8/P7/1k6/8/8/8/8/K7 w - - 0 1", "a7a8q", {}),
    "promotion to a knight": ("8/3q1P1k/8/P7/7P/2K5/8/8 w - - 0 1", "f7f8n", {}),
    "en passant": ("8/8/8/3pP2k/8/8/8/K7 w - d6 0 1", "e5d6", {}),
    "castling": ("3k4/8/8/8/8/8/1r6/R3K3 w Q - 0 1", "e1c1", {}),
}


@pytest.mark.parametrize("case", KNOWN)
def test_known_answers_for_both_colours(stockfish, case):
    fen, best, expected = KNOWN[case]
    questions = both_colours(fen, best)
    found = ask(stockfish, *(("analyse", {"position": fen, "depth": 12}) for fen, _ in questions))
    for (fen, best), data in zip(questions, found):
        first = (data["lines"] or [{}])[0]
        assert expected.items() <= (data | first).items()
        if best:
            assert first["moves_uci"][0] == best
            assert ("White" in first["verdict"]) == (chess.Board(fen).turn == (first["win_percent"] > 50))


def test_a_repetition_is_seen_only_with_the_moves_before_it(stockfish):
    queen_up = "7k/8/8/8/8/8/8/KQ6 w - - 0 1"
    shuffle = ["Qb2", "Kg8", "Qb1", "Kh8"] * 2
    again = chess.Board(queen_up)
    for move in shuffle[:-1]:
        again.push_san(move)
    question = {"position": queen_up, "moves": ["Kh8"], "depth": 10}
    with_moves, without = ask(
        stockfish,
        ("compare_moves", question | {"played": shuffle[:-1]}),
        ("compare_moves", question | {"position": again.fen()}),
    )
    assert with_moves["moves"][0]["centipawns"] == 0  # Black gets a draw by repeating a third time
    assert without["moves"][0]["win_percent"] < 25


def test_compares_moves(stockfish):
    # The fool's mate: 2. g4 allows Qh4 mate.
    [data] = ask(
        stockfish,
        ("compare_moves", {"position": START, "played": ["f3", "e5"], "moves": ["g4", "Nc3", "g2g4"], "depth": 10}),
    )
    assert [move["move"] for move in data["moves"]] == ["g4", "Nc3"]
    blunder, fine = data["moves"]
    assert (blunder["mate_in"], blunder["best_reply"], blunder["best_reply_uci"]) == (-1, "Qh4#", "d8h4")
    assert blunder["centipawn_loss"] is None
    assert blunder["win_percent_loss"] == data["best_move"]["win_percent"]
    assert fine["win_percent_loss"] < 15
    assert data["best_move"]["win_percent_loss"] == 0


def test_moves_that_end_the_game_are_scored_by_the_rules(stockfish):
    [data] = ask(
        stockfish,
        ("compare_moves", {"position": "7k/8/6K1/5Q2/8/8/8/8 w - - 0 1", "moves": ["Qf7", "Qf8", "Qg4"], "depth": 8}),
    )
    stalemate, mate, slow = data["moves"]
    assert (stalemate["verdict"], stalemate["win_percent_loss"]) == ("Draw by stalemate", 50)
    assert (mate["verdict"], mate["best_reply"], mate["win_percent_loss"]) == ("White mates in 1", None, 0)
    assert slow["mate_in"] > 1


def test_lines_are_legal_and_ordered(stockfish):
    [data] = ask(stockfish, ("analyse", {"position": START, "played": ["e4", "c5"], "depth": 12, "lines": 5}))
    scores = [line["centipawns"] for line in data["lines"]]
    assert len(scores) == data["lines_requested"] == 5
    assert scores == sorted(scores, reverse=True)
    for line in data["lines"]:
        board = chess.Board()
        for move in ["e4", "c5", *line["moves"]]:
            board.push_san(move)
        assert [move.uci() for move in board.move_stack[2:]] == line["moves_uci"]


def test_fewer_lines_if_there_are_fewer_moves(stockfish):
    [data] = ask(stockfish, ("analyse", {"position": "7r/8/8/8/8/1k6/8/K7 w - - 0 1", "lines": 5, "depth": 5}))
    assert len(data["lines"]) == 1


def test_a_very_short_time_still_gets_an_answer(stockfish):
    [data] = ask(stockfish, ("analyse", {"position": START, "time_ms": 1, "lines": 5}))
    assert data["depth"] >= 1
    assert len(data["lines"]) == 5
    assert data["stopped_early"]


def random_positions(count, seed):
    """Positions from random but legal games. The seed makes them the same on every run."""
    chance, positions = random.Random(seed), []
    while len(positions) < count:
        board = chess.Board()
        for _ in range(chance.randint(4, 60)):
            if board.is_game_over():
                break
            board.push(chance.choice(list(board.legal_moves)))
        if not board.is_game_over():
            positions.append([move.uci() for move in board.move_stack])
    return positions


def test_100_questions_in_two_orders_get_the_same_answers(stockfish):
    questions = []
    for number, played in enumerate(random_positions(100, seed=1)):
        position = {"position": START, "played": played, "depth": 3 + number % 8}
        if number % 4 == 3:
            moves = [move.uci() for move in chess_after(played).legal_moves][:2]
            questions.append(("compare_moves", position | {"moves": moves}))
        else:
            questions.append(("analyse", position | {"lines": 1 + number % 3}))
    # The same position deep and shallow, which is what an engine that remembers gets wrong.
    questions += [("analyse", questions[0][1] | {"depth": depth}) for depth in (14, 3)]
    order = list(range(len(questions)))
    random.Random(2).shuffle(order)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(ask, stockfish, *questions)
        second = pool.submit(ask, stockfish, *(questions[i] for i in order))
    assert [first.result()[i] for i in order] == second.result()


# Seeds of random positions in which one move is clearly best: first those that Stockfish 19 finds late, then early.
HARD = [36, 62, 64, 96, 147, 185, 212, 226, 260, 272, 283, 351]
HARD += [367, 368, 379, 403, 428, 442, 465, 572, 611, 624, 647, 758]
EASY = [15, 19, 22, 25, 29, 33, 34, 46]
UNCLEAR = [0, 1, 2, 3, 4, 5]


def by_hand(stockfish, played):
    """Ask a new Stockfish for the best move at each depth and the lead of the best move, without python-chess."""

    def search(lines):
        engine = subprocess.Popen([stockfish], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        engine.stdin.write(f"setoption name Hash value 64\nsetoption name MultiPV value {lines}\n")
        engine.stdin.write(f"position startpos moves {' '.join(played)}\ngo depth 12\n")
        engine.stdin.flush()
        reports = []
        while (words := engine.stdout.readline().split())[:1] != ["bestmove"]:
            if "pv" in words and "lowerbound" not in words and "upperbound" not in words:
                reports.append(words)
        engine.communicate("quit\n")
        return reports

    def chance(words):
        kind, value = words[words.index("score") + 1 :][:2]
        if kind == "mate":
            return 100 if int(value) > 0 else 0
        return 100 / (1 + math.exp(-0.00368208 * max(-1000, min(1000, int(value)))))

    best = {int(words[2]): words[words.index("pv") + 1] for words in search(1)}
    last = {words[words.index("multipv") + 1]: words for words in search(2)}
    lead = chance(last["1"]) - chance(last["2"]) if "2" in last else None
    agreed = last["1"][last["1"].index("pv") + 1] == best[12]
    return best, lead, agreed


def test_how_hard_agrees_with_an_independent_calculation(stockfish):
    games = [random_positions(1, seed)[0] for seed in HARD + EASY + UNCLEAR]
    with ThreadPoolExecutor(4) as pool:
        measured = list(pool.map(lambda played: by_hand(stockfish, played), games))
    questions, expected = [], []
    for played, (best, lead, agreed) in zip(games, measured):
        for move in {best[12], best[1]}:  # the best move, and perhaps one that only looked best
            questions.append(("how_hard", {"position": START, "played": played, "move": move}))
            wrong = [depth for depth in best if best[depth] != move]
            if not agreed or (lead is not None and lead < 10):
                expected.append(("not rated", None))
            elif move != best[12]:
                expected.append(("not settled", None))
            else:
                expected.append(("settled", max(wrong, default=0) + 1))
    with ThreadPoolExecutor(4) as pool:
        parts = pool.map(lambda start: ask(stockfish, *questions[start::4]), range(4))
    found = [None] * len(questions)
    for start, part in enumerate(parts):
        found[start::4] = part
    assert [(data["result"], data["settled_at_depth"]) for data in found] == expected
    rated = [depth for result, depth in expected if result == "settled"]
    assert len(rated) >= 20 and max(rated) > 4  # with another Stockfish they may differ a little
    assert {result for result, _ in expected} == {"settled", "not settled", "not rated"}


def test_a_blunder_is_never_rated_as_clearly_best(stockfish):
    # Stockfish 19 at depth 12 has Ng1 as its best move, or Nxd4 if it looks for two moves. Ng1 loses a lot.
    fen = "rnb2b1r/1p2pk1p/p3q1p1/2p1Pp2/3p1PnP/N5P1/PPPPN1R1/R1BQKB2 w Q - 6 15"
    [data] = ask(stockfish, ("how_hard", {"position": fen, "move": "Ng1"}))
    assert data["result"] != "settled"


def test_a_worse_move_in_a_won_game_is_not_called_as_good(stockfish):
    fen = "4k3/8/8/8/3q4/8/PPPQ1PPP/RNB1KBNR w KQ - 0 1"
    [data] = ask(stockfish, ("compare_moves", {"position": fen, "moves": ["Nf3"], "depth": 12}))
    assert data["moves"][0]["win_percent_loss"] == 0 and data["moves"][0]["centipawn_loss"] > 300
    assert data["moves"][0]["loss"].endswith("centipawns, too little to change the win chance")


def test_the_only_legal_move_is_settled_from_the_start(stockfish):
    [data] = ask(stockfish, ("how_hard", {"position": "7r/8/8/8/8/1k6/8/K7 w - - 0 1", "move": "Kb1"}))
    assert (data["result"], data["settled_at_depth"], data["lead"]) == ("settled", 1, None)


def test_how_hard_is_not_changed_by_a_deep_search_before_it(stockfish):
    questions = []
    for played in random_positions(8, seed=4):
        move = next(iter(chess_after(played).legal_moves)).uci()
        questions.append(("how_hard", {"position": START, "played": played, "move": move}))
    deep = [("analyse", {**arguments, "depth": 14}) for _, arguments in questions]
    for _, arguments in deep:
        del arguments["move"]
    mixed = [question for pair in zip(deep, questions) for question in pair]
    assert ask(stockfish, *mixed)[1::2] == ask(stockfish, *questions)


def chess_after(moves):
    board = chess.Board()
    for move in moves:
        board.push_uci(move)
    return board


class Program:
    def __init__(self, path):
        self.path = path


def children(pid):
    with open(f"/proc/{pid}/task/{pid}/children") as file:
        return [int(child) for child in file.read().split()]


def busy(pid):
    """Processor time used so far."""
    with open(f"/proc/{pid}/stat") as file:
        return sum(map(int, file.read().rsplit(")", 1)[1].split()[11:13]))


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="looks at processes in /proc")
def test_cancelling_a_crash_and_leaving_with_a_real_engine(stockfish):
    server = Raw(Program(stockfish), "--max-depth", "60")
    try:
        # Start the engine first: that alone takes about half a second of processor time, which is not yet a search.
        server.send(tool_call(0, "analyse", position=START, depth=5))
        assert server.receive()["result"]["structuredContent"]["depth"] == 5
        [engine] = children(server.process.pid)
        started = busy(engine)

        # Cancelled: the engine stops working but stays.
        server.send(tool_call(1, "analyse", position=START, depth=60))
        assert wait_until(lambda: busy(engine) > started + 20)
        server.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}})
        server.send(tool_call(2, "analyse", position=START, depth=5))
        while (answer := server.receive())["id"] != 2:
            pass
        assert answer["result"]["structuredContent"]["depth"] == 5
        assert children(server.process.pid) == [engine]
        used = busy(engine)
        assert not wait_until(lambda: busy(engine) > used + 5, seconds=0.5)

        # Killed during a search: that question fails and the next gets a new engine.
        server.send(tool_call(3, "analyse", position=START, depth=60))
        assert wait_until(lambda: busy(engine) > used + 20)
        os.kill(engine, signal.SIGKILL)
        answer = server.receive()["result"]
        assert answer["isError"] and "Ask again" in answer["content"][0]["text"]
        server.send(tool_call(4, "analyse", position=START, depth=5))
        assert server.receive()["result"]["structuredContent"]["depth"] == 5
        [new] = children(server.process.pid)
        assert new != engine and not alive(engine)

        # The client leaves during a search.
        server.send(tool_call(5, "analyse", position=START, depth=60))
        assert wait_until(lambda: busy(new) > 50)
        server.finish()
        assert wait_until(lambda: not alive(new))
    finally:
        server.process.kill()
        server.process.communicate()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="looks at processes in /proc")
def test_a_real_engine_ends_when_the_server_is_killed(stockfish):
    server = Raw(Program(stockfish), "--max-depth", "60")
    server.send(tool_call(1, "analyse", position=START, depth=60))
    assert wait_until(lambda: children(server.process.pid) and busy(children(server.process.pid)[0]) > 50)
    [engine] = children(server.process.pid)
    server.process.kill()
    server.process.communicate()
    assert wait_until(lambda: not alive(engine))


def test_a_client_session_with_a_real_engine(stockfish):
    server = StdioServerParameters(
        command=sys.executable, args=["-m", "chess_analysis_mcp", "--engine", str(stockfish)]
    )

    async def run():
        async with Client(server) as client:
            info = await client.call_tool("engine_info")
            assert info.structured_content["engine"].startswith("Stockfish ")
            found = await client.call_tool("analyse", {"position": "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"})
            assert found.structured_content["lines"][0]["moves"] == ["Ra8#"]
            assert "White mates in 1" in found.content[0].text

    asyncio.run(run())
