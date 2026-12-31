"""Read positions and moves, and say in words what is wrong with them.

Every error is a ToolError, whose text the model gets to read.
"""

import re

import chess
from mcp.server.mcpserver.exceptions import ToolError

UCI = re.compile(r"[a-h][1-8][a-h][1-8][qrbn]?")
CASTLING = {"O-O": True, "0-0": True, "O-O-O": False, "0-0-0": False}  # whether it is on the king's side
MOST_HALFMOVES = 150  # without a capture or pawn move, because the game ends there
MOST_MOVES = 9999
PIECES = (chess.KING, chess.QUEEN, chess.ROOK, chess.BISHOP, chess.KNIGHT, chess.PAWN)
PROBLEMS = {
    chess.STATUS_EMPTY_BOARD: "there are no pieces on the board",
    chess.STATUS_TOO_MANY_KINGS: "a side has more than one king",
    chess.STATUS_PAWNS_ON_BACKRANK: "a pawn stands on the first or last rank",
    # Such positions can also have more moves than Stockfish has room for.
    chess.STATUS_TOO_MUCH_MATERIAL: "a side has more pieces than its missing pawns allow",
    chess.STATUS_INVALID_CASTLING_RIGHTS: "the castling rights do not fit the places of the kings and rooks",
    chess.STATUS_INVALID_EP_SQUARE: "no pawn can just have passed the en passant square",
}


def name(color: chess.Color) -> str:
    return "White" if color else "Black"


def read_position(position: str, moves: list[str]) -> chess.Board:
    """Return the board after `moves`. It remembers them, because a repetition cannot be seen without them."""
    try:
        board = chess.Board() if position.strip() == "startpos" else chess.Board(position)
    except ValueError as error:
        raise ToolError(f"The position is not a FEN: {error}. Give a full FEN, or startpos.") from error
    if position.strip() != "startpos" and len(position.split()) < 4:
        raise ToolError(
            "The FEN is not complete. After the pieces it must say whose move it is, the castling rights and the "
            "en passant square, for example `w KQkq -`."
        )
    if problem := _problem(board):
        raise ToolError(f"The position is not possible: {problem}. Check the FEN.")
    for number, text in enumerate(moves, 1):
        try:
            board.push(read_move(board, text))
        except ToolError as error:
            raise ToolError(f"Move {number} of {len(moves)}: {error}") from error
    return board


def _problem(board: chess.Board) -> str | None:
    status = board.status()
    for flag, words in PROBLEMS.items():
        if status & flag:
            return words
    for color in chess.COLORS:
        if board.king(color) is None:
            return f"{name(color)} has no king"
    if status & chess.STATUS_OPPOSITE_CHECK:
        return f"{name(not board.turn)} is in check although it is {name(board.turn)}'s move"
    if status:
        return "the king is attacked in a way that no move can lead to"
    if board.halfmove_clock > MOST_HALFMOVES or board.fullmove_number > MOST_MOVES:
        return f"its move numbers are above {MOST_HALFMOVES} and {MOST_MOVES}"
    return None


def read_move(board: chess.Board, text: str) -> chess.Move:
    """Read a legal move written as Nf3 or g1f3."""
    text = text.strip()
    if end := ended(board):  # there can be legal moves left after an automatic draw
        raise ToolError(f"`{text}` is not legal: the game is over: {end}.")
    if move := _parse(board, text):
        return move
    raise ToolError(f"`{text}` {_why_not(board, text)}.")


def _parse(board: chess.Board, text: str) -> chess.Move | None:
    try:
        move = board.parse_san(text)  # reads g1f3 as well
    except ValueError:
        return None
    return move or None  # python-chess also reads "--", which passes the turn


def _why_not(board: chess.Board, text: str) -> str:
    us, them = name(board.turn), name(not board.turn)
    from_square, piece, targets = _meaning(board, text)
    if piece is None and from_square is None:
        return "is not a chess move. Write moves like Nf3, exd5, O-O, e8=Q or g1f3"

    if _is_theirs(board, text, from_square, targets):
        return f"is not legal: it is {us}'s move, not {them}'s"
    if piece is None:
        return f"is not legal: there is no piece on {chess.square_name(from_square)}"

    legal = [move for move in targets if board.is_legal(move)]
    if queening := next((move for move in legal if move.promotion == chess.QUEEN), None):
        return f"is not complete: say what the pawn becomes, for example {board.san(queening)}"
    if len(legal) > 1:
        return f"could be more than one move. Write {' or '.join(sorted(board.san(move) for move in legal))}"
    if legal:  # such as e2e4q, or Kg1 for castling
        return f"is not written correctly. Write {board.san(legal[0])}"
    if text in CASTLING or (piece == chess.KING and UCI.fullmatch(text) and _castles(text)):
        return f"is not legal: {_why_no_castling(board, text)}"
    if targets and board.is_check():
        return f"is not legal: {us} is in check and this does not stop it"
    if targets:
        return f"is not legal: it would leave {us}'s king in check"

    kind = chess.piece_name(piece)
    if from_square is None:
        why = f"no {us.lower()} {kind}{_origin(text)} can go to {_target(text)}"
    else:
        why = f"the {kind} on {chess.square_name(from_square)} cannot go to {text[2:4]}"
    options = sorted(board.san(move) for move in board.legal_moves if board.piece_type_at(move.from_square) == piece)
    return f"is not legal: {why}. " + (
        f"Legal {kind} moves: {', '.join(options)}" if options else f"{us} has no legal {kind} moves"
    )


def _is_theirs(board: chess.Board, text: str, from_square: int | None, targets: list[chess.Move]) -> bool:
    """Whether the move can only be meant for the side that is not to move."""
    if from_square is not None:
        return board.color_at(from_square) == (not board.turn)
    if targets or (text in CASTLING and _may_castle(board, CASTLING[text])):
        return False
    others = board.copy(stack=False)
    others.turn = not board.turn
    others.ep_square = None
    return _parse(others, text) is not None


def _meaning(board: chess.Board, text: str) -> tuple[int | None, int | None, list[chess.Move]]:
    """Return the square the move starts from and its piece, as far as the text says, and all moves that fit it.

    The moves may leave the king in check.
    """
    if text in CASTLING:
        return None, chess.KING, []
    if UCI.fullmatch(text):
        start = chess.parse_square(text[:2])
        fits = [m for m in board.pseudo_legal_moves if m.uci()[:4] == text[:4]]
        return start, board.piece_type_at(start), fits
    match = chess.SAN_REGEX.match(text)
    if not match:
        return None, None, []
    piece = chess.PIECE_SYMBOLS.index(match[1].lower()) if match[1] else chess.PAWN
    fits = [
        move
        for move in board.pseudo_legal_moves
        if board.piece_type_at(move.from_square) == piece
        and chess.square_name(move.to_square) == match[4]
        and match[2] in (None, chess.square_name(move.from_square)[0])
        and match[3] in (None, chess.square_name(move.from_square)[1])
        and (piece != chess.PAWN or match[2] or not board.is_capture(move))
    ]
    return None, piece, fits


def _target(text: str) -> str:
    return chess.SAN_REGEX.match(text)[4]


def _origin(text: str) -> str:
    """Say where the piece should come from, as far as the text says."""
    _, file, rank, *_ = chess.SAN_REGEX.match(text).groups()
    if file and rank:
        return f" on {file}{rank}"
    return f" on the {file}-file" if file else f" on rank {rank}" if rank else ""


def _castles(uci: str) -> bool:
    return uci in ("e1g1", "e1c1", "e8g8", "e8c8")


def _may_castle(board: chess.Board, kingside: bool) -> bool:
    has_right = board.has_kingside_castling_rights if kingside else board.has_queenside_castling_rights
    return has_right(board.turn)


def _why_no_castling(board: chess.Board, text: str) -> str:
    us = name(board.turn)
    kingside = CASTLING[text] if text in CASTLING else text[2] == "g"
    if not _may_castle(board, kingside):
        return f"{us} cannot castle there: the right to castle there is gone"
    if board.is_check():
        return f"{us} cannot castle there: {us} is in check"
    return f"{us} cannot castle there: a piece is in the way, or the king would pass an attacked square"


def ended(board: chess.Board) -> str | None:
    """Say how the game ended, if it did without anyone having to claim it."""
    if board.is_checkmate():
        return "checkmate"
    if board.is_stalemate():
        return "stalemate"
    if board.is_insufficient_material():
        return "insufficient material"
    if board.is_seventyfive_moves():
        return "seventy-five-move rule"
    if board.is_fivefold_repetition():
        return "fivefold repetition"
    return None


def draw_claim(board: chess.Board) -> str | None:
    """Say why the players may claim a draw in this position, if they may."""
    if board.is_repetition(3):
        return "threefold repetition"
    if board.is_fifty_moves():
        return "fifty-move rule"
    return None


def contacts(board: chess.Board) -> list[dict]:
    """List for each piece the enemy pieces that attack it and the pieces of its own side that guard it.

    Only direct ones: a piece behind another on the same line does not count. Pinned pieces do, and are marked.
    """
    passing = {}  # pawns that can be taken en passant, which no piece attacks on their own square
    for move in board.generate_legal_ep():
        square = chess.square(chess.square_file(move.to_square), chess.square_rank(move.from_square))
        passing.setdefault(square, []).append(move.from_square)
    found = []
    for color in chess.COLORS:
        for square in _ordered(board, color):
            is_king = square == board.king(color)
            found.append(
                {
                    "side": name(color),
                    "piece": _full_name(board, square),
                    "attacked_by": _names(board, [*board.attackers(not color, square), *passing.get(square, [])]),
                    "guarded_by": [] if is_king else _names(board, board.attackers(color, square)),
                    "pinned": board.is_pinned(color, square),
                }
            )
    return found


def move_facts(board: chess.Board, move: chess.Move) -> str:
    """Say in words what a legal move changes on the board. Only direct attackers and guards count, as in contacts."""
    after = board.copy()
    after.push(move)
    if end := ended(after):
        return "Checkmate." if end == "checkmate" else f"Draw by {end}."

    old = {contact["piece"]: contact for contact in contacts(board) if contact["side"] == name(board.turn)}
    found = contacts(after)
    pinned = {contact["piece"] for contact in found if contact["pinned"]}
    square = move.to_square
    if board.is_castling(move):  # the rook is what matters then
        square = chess.square(5 if chess.square_file(square) == 6 else 3, chess.square_rank(square))
    moved = _full_name(after, square)
    [own] = [contact for contact in found if contact["piece"] == moved and contact["side"] == name(board.turn)]

    def listed(names: list[str]) -> str:
        return ", ".join(f"{n} (pinned)" if n in pinned else n for n in names) or "nothing"

    attacks = [c["piece"] for c in found if moved in c["attacked_by"]]
    guards = [c["piece"] for c in found if moved in c["guarded_by"]]
    text = [
        f"{moved} attacks {', '.join(attacks) or 'nothing'} and guards {', '.join(guards) or 'nothing'}.",
        f"It is attacked by {listed(own['attacked_by'])} and guarded by {listed(own['guarded_by'])}.",
    ]
    before = {(attacker, contact["piece"]) for contact in contacts(board) for attacker in contact["attacked_by"]}
    opened = [
        f"{attacker} attacks {contact['piece']}"
        for contact in found
        for attacker in contact["attacked_by"]
        if moved not in (attacker, contact["piece"]) and (attacker, contact["piece"]) not in before
    ]
    if opened:
        text.append(f"The move opens a line: {', '.join(opened)}.")
    left = [
        contact["piece"]
        for contact in found
        if not contact["guarded_by"] and old.get(contact["piece"], {}).get("guarded_by") and contact["piece"] != moved
    ]
    if left:
        text.append(f"No longer guarded: {', '.join(left)}.")
    hanging = [
        f"{contact['side']}'s {contact['piece']} (by {listed(contact['attacked_by'])})"
        for contact in found
        if contact["attacked_by"] and not contact["guarded_by"] and not contact["piece"].startswith("K")
    ]
    text.append(f"Attacked and not guarded now: {', '.join(hanging) or 'nothing'}.")
    return " ".join(text)


def _names(board: chess.Board, squares) -> list[str]:
    squares = set(squares)
    return [_full_name(board, s) for color in chess.COLORS for s in _ordered(board, color) if s in squares]


def _full_name(board: chess.Board, square: chess.Square) -> str:
    kind = board.piece_type_at(square)
    return ("pawn " if kind == chess.PAWN else chess.piece_symbol(kind).upper()) + chess.square_name(square)


def _ordered(board: chess.Board, color: chess.Color) -> list[chess.Square]:
    return [square for kind in PIECES for square in board.pieces(kind, color)]


def pieces(board: chess.Board, color: chess.Color) -> list[str]:
    """List the pieces as Kg1, Qd1, ... and the pawns by square alone."""
    return [
        (chess.piece_symbol(kind).upper() if kind != chess.PAWN else "") + chess.square_name(square)
        for kind in PIECES
        for square in board.pieces(kind, color)
    ]
