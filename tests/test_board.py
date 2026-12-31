import random

import chess
import pytest
from mcp.server.mcpserver.exceptions import ToolError

from chess_analysis_mcp.board import contacts, draw_claim, ended, move_facts, pieces, read_move, read_position

START = "startpos"
QUEENS = "QQQQQQQQ/QQQQQQQ1/8/8/8/8/8/K6k w - - 0 1"


def position(fen, *moves):
    return read_position(fen, list(moves))


def test_reads_a_start_position_and_the_moves_played_from_it():
    board = position(START, "e4", "e7e5", "Nf3")
    assert board.fen() == "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2"
    assert len(board.move_stack) == 3  # kept, because repetition cannot be seen without them


@pytest.mark.parametrize(
    "fen, text, uci",
    [
        (START, "Nf3", "g1f3"),
        (START, "g1f3", "g1f3"),
        (START, " e4 ", "e2e4"),
        ("4k3/8/8/8/8/8/8/4K2R w K - 0 1", "O-O", "e1g1"),
        ("4k3/8/8/8/8/8/8/4K2R w K - 0 1", "0-0", "e1g1"),
        ("4k3/8/8/8/8/8/8/4K2R w K - 0 1", "e1g1", "e1g1"),
        ("8/P6k/8/8/8/8/8/K7 w - - 0 1", "a8=N", "a7a8n"),
        ("8/P6k/8/8/8/8/8/K7 w - - 0 1", "a7a8q", "a7a8q"),
        ("4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1", "exd6", "e5d6"),
    ],
)
def test_reads_both_notations(fen, text, uci):
    assert read_move(position(fen), text).uci() == uci


@pytest.mark.parametrize(
    "fen, text, reason",
    [
        (START, "Nf6", "`Nf6` is not legal: it is White's move"),
        (START, "g8f6", "`g8f6` is not legal: it is White's move"),
        (START, "Nf5", "no white knight can go to f5. Legal knight moves: Na3, Nc3, Nf3, Nh3"),
        (START, "g1g3", "the knight on g1 cannot go to g3"),
        (START, "e4e5", "there is no piece on e4"),
        (START, "Rd4", "no white rook can go to d4. White has no legal rook moves"),
        (START, "O-O", "White cannot castle there: a piece is in the way, or the king would pass an attacked square"),
        ("4k3/8/8/8/8/8/8/4K2R w - - 0 1", "O-O", "the right to castle there is gone"),
        ("4k3/8/8/8/8/8/4r3/4K2R w K - 0 1", "e1g1", "White is in check"),
        ("4k3/4r3/8/8/8/8/4N3/4K3 w - - 0 1", "Nc3", "it would leave White's king in check"),
        ("4k3/4r3/8/8/8/8/3N4/4K3 w - - 0 1", "Nb3", "White is in check and this does not stop it"),
        ("8/P6k/8/8/8/8/8/K7 w - - 0 1", "a8", "say what the pawn becomes, for example a8=Q"),
        ("8/P6k/8/8/8/8/8/K7 w - - 0 1", "a7a8", "say what the pawn becomes, for example a8=Q"),
        ("3r3k/4P3/8/8/8/8/8/K7 w - - 0 1", "exd8", "say what the pawn becomes, for example exd8=Q"),
        ("3r3k/4P3/8/8/8/8/8/K7 w - - 0 1", "e7d8", "say what the pawn becomes, for example exd8=Q"),
        # The move is legal, but not written like this.
        (START, "e2e4q", "`e2e4q` is not written correctly. Write e4."),
        (START, "e4=Q", "`e4=Q` is not written correctly. Write e4."),
        (START, "b1c3n", "`b1c3n` is not written correctly. Write Nc3."),
        ("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1", "Kg1", "`Kg1` is not written correctly. Write O-O."),
        ("r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1", "Kc1", "`Kc1` is not written correctly. Write O-O-O."),
        ("4k3/8/8/8/8/8/8/KN3N2 w - - 0 1", "Nd2", "`Nd2` could be more than one move. Write Nbd2 or Nfd2"),
        # The other side could play these too, but that is not the reason.
        ("4r1k1/5n2/8/8/4N3/8/8/4K3 w - - 0 1", "Nd6", "it would leave White's king in check"),
        ("4r1k1/5n2/8/8/8/8/8/N3K3 w - - 0 1", "Nb3", "White is in check and this does not stop it"),
        ("rnbqk2r/ppppbppp/5n2/4p3/4P3/2N5/PPPP1PPP/R1BQKBNR w KQkq - 0 1", "O-O", "a piece is in the way"),
        ("4k3/8/8/3p4/2P5/8/8/4K3 w - - 0 1", "exd5", "pawn on the e-file can go to d5. Legal pawn moves: c5, cxd5"),
        ("4k3/p7/8/8/8/5N2/8/4K3 w - - 0 1", "Nbd2", "no white knight on the b-file can go to d2"),
        ("4k3/p7/8/8/8/5N2/8/4K3 w - - 0 1", "N1d2", "no white knight on rank 1 can go to d2"),
        ("4k3/8/8/8/8/8/8/3NK3 w - - 0 1", "Nc3", "the game is over: insufficient material"),
        ("4k3/8/8/8/8/8/4p3/R3K3 w - - 150 120", "Ra2", "the game is over: seventy-five-move rule"),
        (START, "castle", "`castle` is not a chess move. Write moves like Nf3, exd5, O-O, e8=Q or g1f3"),
        (START, "", "is not a chess move"),
        (START, "--", "is not a chess move"),
        (START, "0000", "is not a chess move"),
        (START, "e2e4\nquit", "is not a chess move"),
        ("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", "Kg8", "the game is over: stalemate"),
    ],
)
def test_says_why_a_move_is_illegal(fen, text, reason):
    with pytest.raises(ToolError) as error:
        read_move(position(fen), text)
    assert reason in str(error.value)


def test_names_the_illegal_move_among_those_played():
    with pytest.raises(ToolError, match=r"^Move 3 of 3: `Nf6` is not legal"):
        position(START, "e4", "e5", "Nf6")


def test_no_move_can_follow_an_automatic_draw():
    with pytest.raises(ToolError, match="^Move 17 of 17: `e4` is not legal: the game is over: fivefold repetition"):
        position(START, *["Nf3", "Nf6", "Ng1", "Ng8"] * 4, "e4")


@pytest.mark.parametrize("fen", ["r3k2r/8/8/8/8/8/8/R3K2R", "4k3/8/8/8/8/8/8/R3K3 w", "4k3/8/8/8/8/8/8/R3K3 w -"])
def test_guesses_no_missing_part_of_a_fen(fen):
    with pytest.raises(ToolError, match="whose move it is, the castling rights and the en passant square"):
        position(fen)


def test_the_move_numbers_of_a_fen_may_be_missing():
    assert position("4k3/8/8/8/8/8/8/R3K3 b - -").turn == chess.BLACK


@pytest.mark.parametrize(
    "fen, reason",
    [
        ("", "not a FEN"),
        ("hello", "not a FEN"),
        ("8/8/8/8/8/8/8/8 w - - 0 1", "no pieces"),
        ("4k3/8/8/8/8/8/8/8 w - - 0 1", "White has no king"),
        ("4k3/8/8/8/8/8/8/4K2K w - - 0 1", "more than one king"),
        ("4k3/8/8/8/8/8/8/P3K3 w - - 0 1", "first or last rank"),
        ("4k3/4R3/8/8/8/8/8/4K3 w - - 0 1", "Black is in check although it is White's move"),
        ("4k3/8/8/8/8/8/8/4K3 w KQ - 0 1", "castling"),
        ("4k3/8/8/8/8/8/8/4K3 w - e6 0 1", "en passant"),
        ("4k3/8/8/8/8/8/8/4K3 w - - 0 99999999999999", "move numbers"),
        ("4k3/8/8/8/8/8/8/4K3 w - - 9999999 1", "move numbers"),
        ("4k3/8/8/8/8/8/8/4K3 w - - -5 1", "not a FEN"),
        (QUEENS, "more pieces than its missing pawns allow"),
        ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1\nquit", "not a FEN"),
    ],
)
def test_says_what_is_wrong_with_a_position(fen, reason):
    with pytest.raises(ToolError, match=reason):
        position(fen)


@pytest.mark.parametrize(
    "fen, moves, result",
    [
        (START, ["f3", "e5", "g4", "Qh4"], "checkmate"),
        ("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1", [], "stalemate"),
        ("4k3/8/8/8/8/8/8/3NK3 w - - 0 1", [], "insufficient material"),
        ("4k3/8/8/8/8/8/8/R3K3 w - - 149 90", ["Ra2"], "seventy-five-move rule"),
        (START, ["Nf3", "Nf6", "Ng1", "Ng8"] * 4, "fivefold repetition"),
        (START, ["Nf3", "Nf6", "Ng1", "Ng8"] * 2, None),
        (START, [], None),
    ],
)
def test_knows_when_a_game_is_over(fen, moves, result):
    assert ended(position(fen, *moves)) == result


def test_knows_when_a_draw_can_be_claimed():
    assert draw_claim(position(START, *["Nf3", "Nf6", "Ng1", "Ng8"] * 2)) == "threefold repetition"
    assert draw_claim(position("4k3/8/8/8/8/8/8/R3K3 w - - 100 90")) == "fifty-move rule"
    assert draw_claim(position(START)) is None


def test_lists_pieces_on_their_squares():
    board = position("4k3/pp6/8/8/8/8/P7/R3K2R w KQ - 0 1")
    assert pieces(board, chess.WHITE) == ["Ke1", "Ra1", "Rh1", "a2"]
    assert pieces(board, chess.BLACK) == ["Ke8", "a7", "b7"]


def contact(fen, side, piece):
    [found] = [c for c in contacts(position(fen)) if (c["side"], c["piece"]) == (side, piece)]
    return found["attacked_by"], found["guarded_by"], found["pinned"]


def test_what_attacks_and_guards_a_piece():
    fen = "4k3/8/2p1p3/3n4/8/2N5/8/3RK3 w - - 0 1"
    assert contact(fen, "Black", "Nd5") == (["Rd1", "Nc3"], ["pawn c6", "pawn e6"], False)
    assert contact(fen, "White", "Nc3") == (["Nd5"], [], False)
    assert contact(fen, "White", "Rd1") == ([], ["Ke1", "Nc3"], False)
    assert contact(fen, "Black", "pawn c6") == ([], [], False)


def test_every_piece_is_listed_once_and_nobody_guards_a_king():
    listed = contacts(position(START))
    assert len(listed) == len({(c["side"], c["piece"]) for c in listed}) == 32
    assert contact(START, "White", "Ke1") == ([], [], False)


def test_the_king_in_check_is_attacked():
    assert contact("4k3/8/8/8/8/8/8/K3R3 b - - 0 1", "Black", "Ke8") == (["Re1"], [], False)


def test_a_piece_in_the_way_stops_an_attack():
    assert contact("r3k3/8/8/p7/8/8/8/R3K3 w - - 0 1", "Black", "Ra8") == ([], [], False)


def test_a_pinned_piece_is_marked_and_still_listed():
    fen = "4r1k1/8/8/8/3p4/4N3/2P5/4K3 w - - 0 1"
    assert contact(fen, "White", "Ne3") == (["Re8", "pawn d4"], [], True)
    assert contact(fen, "White", "pawn c2") == ([], ["Ne3"], False)


def test_a_pawn_that_can_be_taken_en_passant_is_attacked():
    board = position("4k3/3p4/8/4P3/8/8/8/4K3 b - - 0 1", "d5")
    [pawn] = [c for c in contacts(board) if c["piece"] == "pawn d5"]
    assert pawn["attacked_by"] == ["pawn e5"]


@pytest.mark.parametrize(
    "fen, moves, words",
    [
        # A bishop stands between the queen and the pawn, so the queen does not guard it.
        (
            "r1q2rk1/pp2bppp/2n1pn2/2NP4/3P1B2/3B1Q2/PP3PPP/R3R1K1 b - - 0 15",
            ["exd5", "Qd1"],
            "Qd1 attacks nothing and guards Ra1, Re1, Bd3. It is attacked by nothing and guarded by Ra1, Re1. "
            "No longer guarded: Bf4. Attacked and not guarded now: White's pawn d4 (by Nc6).",
        ),
        # A discovered attack, and a pawn that cannot take because it is pinned.
        (
            "1r6/1p2kp2/pq2pn2/3p4/1b1N4/4Q3/P4PPP/2RR2K1 b - - 1 22",
            ["Bd6", "Nf5+"],
            "Nf5 attacks Ke7, Bd6 and guards Qe3. It is attacked by pawn e6 (pinned) and guarded by nothing. "
            "The move opens a line: Qb6 attacks Qe3, Qe3 attacks Qb6, Rd1 attacks pawn d5. "
            "Attacked and not guarded now: White's Nf5 (by pawn e6 (pinned)), Black's Qb6 (by Qe3).",
        ),
        # Castling is told from the rook.
        (
            "r3k2r/8/8/8/8/8/8/R3K2R w KQkq - 0 1",
            ["O-O-O"],
            "Rd1 attacks nothing and guards Rh1. It is attacked by nothing and guarded by Kc1, Rh1. "
            "Attacked and not guarded now: Black's Rh8 (by Rh1).",
        ),
        # En passant.
        (
            "4k3/8/8/8/4p3/8/3P4/4K3 w - - 0 1",
            ["d4"],
            "pawn d4 attacks nothing and guards nothing. It is attacked by pawn e4 and guarded by nothing. "
            "Attacked and not guarded now: White's pawn d4 (by pawn e4).",
        ),
        ("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", ["Ra8"], "Checkmate."),
        ("k7/8/1K6/8/8/8/8/2Q5 w - - 0 1", ["Qc7"], "Draw by stalemate."),
    ],
)
def test_move_facts(fen, moves, words):
    board = chess.Board(fen)
    for move in moves[:-1]:
        board.push_san(move)
    last, before = board.parse_san(moves[-1]), board.fen()
    assert move_facts(board, last) == words
    assert board.fen() == before


def test_move_facts_agree_with_the_position_after_the_move():
    """Any legal move of random games, also castling, promotions and en passant."""
    chance = random.Random(1)
    for _ in range(15):
        board = chess.Board()
        while not board.is_game_over(claim_draw=False) and board.ply() < 120:
            move = chance.choice(list(board.legal_moves))
            words = move_facts(board, move)
            board.push(move)
            if ended(board):
                break
            for contact in contacts(board):
                loose = contact["attacked_by"] and not contact["guarded_by"] and contact["piece"][0] != "K"
                now = words.split("Attacked and not guarded now: ")[1]
                assert bool(loose) == (f"{contact['side']}'s {contact['piece']} (" in now), (board.fen(), words)
