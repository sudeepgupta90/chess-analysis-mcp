"""The data that each tool returns, and the same in words."""

from typing import Literal

import chess
from pydantic import BaseModel, Field

from chess_analysis_mcp.board import contacts, draw_claim, ended, move_facts, name, pieces
from chess_analysis_mcp.engine import Search
from chess_analysis_mcp.scores import describe


class Score(BaseModel):
    centipawns: int | None = Field(
        description="Score in hundredths of a pawn. Positive is good for the side to move, also for Black. "
        "A judgement, not a count of material. Null if there is a forced mate"
    )
    mate_in: int | None = Field(description="Moves to a forced mate, or null. Negative if the side to move gets mated")
    win_percent: float = Field(description="Estimated win chance of the side to move, 0 to 100. Not a promise")
    verdict: str = Field(description="Who is better, in words and by colour. Better by pawns is a score, not material")


class Line(Score):
    moves: list[str] = Field(
        description="Best play for both sides, starting with the side to move. Not what happened in the game. "
        "It can stop in the middle of an exchange"
    )
    moves_uci: list[str] = Field(description="The same line in engine form, as g1f3")
    depth: int = Field(description="Depth of this line")
    after_move: str = Field(
        description="What the first move changes on the board, by the rules of chess. Quote this instead of working it "
        "out. Only direct attackers and guards count. Attacked and not guarded does not always mean lost"
    )
    after_reply: str | None = Field(description="The same for the reply to it, or null without one")


class Position(BaseModel):
    side_to_move: str = Field(description="White or Black: whose move it is, after any moves that were given")
    game_over: str | None = Field(description="How the game ended, or null if it goes on")
    draw_claim: str | None = Field(description="Why a draw may be claimed now, or null")


class Analysis(Position):
    lines_requested: int = Field(description="There are fewer lines if fewer moves are legal")
    lines: list[Line] = Field(description="Best first")
    depth: int = Field(description="Depth really reached, 0 without a search")
    stopped_early: bool = Field(description="Whether the time limit ended the search")
    engine: str | None = Field(description="Engine and version, or null if none was needed")


class ComparedMove(Score):
    move: str = Field(description="The move that these scores are about")
    move_uci: str = Field(description="The same move in engine form")
    centipawn_loss: int | None = Field(
        description="Centipawns lost against the best move. Null if either leads to a forced mate"
    )
    win_percent_loss: float = Field(
        description="Win chance lost against the best move. In a decided game it can be 0 although the move is worse"
    )
    loss: str = Field(description="The loss in words, which also covers decided games")
    best_reply: str | None = Field(
        description="The opponent's strongest answer. Null if the game is over, or the search too short to see one"
    )
    best_reply_uci: str | None = Field(description="The same reply in engine form")
    depth: int = Field(description="Depth really reached, 0 if the move ends the game")
    after_move: str = Field(
        description="What the move changes on the board, by the rules of chess. Quote this instead of working it "
        "out. Only direct attackers and guards count. Attacked and not guarded does not always mean lost"
    )
    after_reply: str | None = Field(description="The same for the reply to it, or null without one")


class Comparison(Position):
    best_move: ComparedMove | None = Field(description="The engine's own choice among all moves")
    moves: list[ComparedMove] = Field(description="The moves asked about, in the order asked")
    stopped_early: bool = Field(description="Whether a time limit ended a search")
    engine: str | None = Field(description="Engine and version, or null if none was needed")


class IllegalMove(BaseModel):
    number: int = Field(description="Its place in the list, from 1")
    move: str = Field(description="The move as it was given")
    reason: str = Field(description="Why it cannot be played")


class Contact(BaseModel):
    side: str = Field(description="White or Black: whose piece it is")
    piece: str = Field(description="The piece and its square, as Nf3 or pawn e4")
    attacked_by: list[str] = Field(
        description="Enemy pieces that attack it directly. This alone does not mean that it is lost"
    )
    guarded_by: list[str] = Field(description="Pieces of its own side that guard it. Always empty for a king")
    pinned: bool = Field(description="Whether it shields its king, and so may be unable to take back")


class Board(Position):
    illegal_move: IllegalMove | None = Field(
        description="The first illegal move, or null. If set, all else describes the board before it"
    )
    fen: str = Field(
        description="The position after the moves, to be used as `position` in other questions. "
        "It does not hold earlier moves, so a repetition cannot be seen in it"
    )
    white: list[str] = Field(description="All of White's pieces with their squares. Pawns are squares alone")
    black: list[str] = Field(description="All of Black's pieces, in the same way")
    contacts: list[Contact] = Field(description="What attacks and guards each piece in this position")
    check: bool = Field(description="Whether the side to move is in check")
    moves: list[str] = Field(description="The moves played, without an illegal one")
    moves_uci: list[str] = Field(description="The same moves in engine form")


class Difficulty(Position):
    move: str | None = Field(description="The move that was rated")
    move_uci: str | None = Field(description="The same move in engine form")
    result: Literal["settled", "not settled", "not rated"] | None = Field(
        description="'settled' if the move stays the best, 'not settled' if another move is best at the end, "
        "'not rated' if no move is clearly best"
    )
    settled_at_depth: int | None = Field(description="First depth from which the move stays the best. Higher is harder")
    best_move: str | None = Field(description="The best move at the end of the search")
    best_move_uci: str | None = Field(description="The same move in engine form")
    lead: float | None = Field(
        description="Points of win chance between the best move and the next. "
        "Null if only one move is legal, or if two searches end with different best moves"
    )
    explanation: str | None = Field(description="What the result means, in words. Null if the game is over")
    depth: int = Field(description="Depth of the search, 0 without one")
    engine: str | None = Field(description="Engine and version, or null if none was needed")


class EngineInfo(BaseModel):
    engine: str = Field(description="Name and version of the chess engine")
    server_version: str = Field(description="Version of this server, not of the engine")
    threads: int = Field(description="Processor threads for a search")
    memory_mb: int = Field(description="Memory for a search, in MB")
    default_depth: int = Field(description="Depth of a search if none is given")
    max_depth: int = Field(description="Highest depth a question may ask for")
    max_time_ms: int = Field(description="Longest time for a question, in milliseconds")
    max_lines: int = Field(description="Most lines that analyse can give")
    repeatable: bool = Field(
        description="Whether the same question by depth gets the same answer, unless the time runs out"
    )


def position_fields(board: chess.Board) -> dict:
    return {"side_to_move": name(board.turn), "game_over": ended(board), "draw_claim": draw_claim(board)}


def both_notations(board: chess.Board, moves: list[chess.Move]) -> dict:
    board = board.copy(stack=False)
    return {"moves": [board.san_and_push(move) for move in moves], "moves_uci": [move.uci() for move in moves]}


def facts_fields(board: chess.Board, move: chess.Move, reply: chess.Move | None = None) -> dict:
    after = board.copy()
    after.push(move)
    return {"after_move": move_facts(board, move), "after_reply": move_facts(after, reply) if reply else None}


def _facts_text(move: str, reply: str | None, facts: Line | ComparedMove) -> list[str]:
    text = [f"   After {move}: {facts.after_move}"]
    return text + ([f"   After the reply {reply}: {facts.after_reply}"] if facts.after_reply else [])


def lines_of(board: chess.Board, search: Search) -> list[Line]:
    return [
        Line(
            **describe(info["score"].relative, board.turn),
            **both_notations(board, info["pv"]),
            depth=info["depth"],
            **facts_fields(board, *info["pv"][:2]),
        )
        for info in search.lines
    ]


def analysis_text(board: chess.Board, analysis: Analysis) -> str:
    if analysis.game_over:
        return _over_text(board)
    us = analysis.side_to_move
    text = [f"{us} to move. {analysis.engine}, depth {analysis.depth}. Numbers are for {us}."]
    if analysis.stopped_early:
        text.append("The time limit ended the search.")
    for number, line in enumerate(analysis.lines, 1):
        moves = board.variation_san(chess.Move.from_uci(move) for move in line.moves_uci)
        text.append(f"{number}. {line.verdict} ({_numbers(line)}): {moves}")
        text += _facts_text(line.moves[0], line.moves[1] if len(line.moves) > 1 else None, line)
    return "\n".join(text + _claim_text(analysis))


def comparison_text(board: chess.Board, comparison: Comparison) -> str:
    if comparison.game_over:
        return _over_text(board)
    us, best = comparison.side_to_move, comparison.best_move
    text = [
        f"{us} to move. {comparison.engine}. Numbers are for {us}.",
        f"Best move: {best.move}. {best.verdict} ({_numbers(best)}, depth {best.depth}).",
    ]
    if comparison.stopped_early:
        text.append("A time limit ended a search, so the depths may differ.")
    if best.move not in [move.move for move in comparison.moves]:
        text += _facts_text(best.move, best.best_reply, best)
    for move in comparison.moves:
        reply = f" Best reply: {move.best_reply}." if move.best_reply else ""
        text.append(f"{move.move}: {move.verdict} ({_numbers(move)}, depth {move.depth}), {move.loss}.{reply}")
        text += _facts_text(move.move, move.best_reply, move)
    return "\n".join(text + _claim_text(comparison))


def loss_text(best: ComparedMove, move: ComparedMove) -> str:
    """Say what a move loses. In a decided game the win chance alone would hide it."""
    if move.win_percent_loss:
        return f"loses {move.win_percent_loss:.1f} points of win chance"
    if move.centipawn_loss:
        return f"loses {move.centipawn_loss} centipawns, too little to change the win chance"
    if best.mate_in is not None and move.mate_in is not None and move.mate_in > best.mate_in:
        moves = move.mate_in - best.mate_in
        count = f"{moves} move{'' if moves == 1 else 's'}"
        return f"mates {count} later" if best.mate_in > 0 else f"gets mated {count} sooner"
    return "loses nothing"


def board_text(board: chess.Board, answer: Board) -> str:
    text = []
    if answer.illegal_move:
        text.append(f"Move {answer.illegal_move.number} is not possible: {answer.illegal_move.reason}")
        text.append("This is the position before it:")
    text += [
        f"{answer.side_to_move} to move" + (", in check." if answer.check else "."),
        f"White: {', '.join(answer.white)}",
        f"Black: {', '.join(answer.black)}",
        f"FEN: {answer.fen}",
        *_contact_text(answer.contacts),
    ]
    if answer.game_over:
        text.append(_over_text(board))
    return "\n".join(text + _claim_text(answer))


def _contact_text(found: list[Contact]) -> list[str]:
    """Name only what matters: pieces that are attacked, and pieces that nothing guards."""
    text = []
    for contact in found:
        if contact.attacked_by and not contact.piece.startswith("K"):
            guards = ", ".join(contact.guarded_by) or "nothing"
            pinned = " It is pinned to its king." if contact.pinned else ""
            attackers = ", ".join(contact.attacked_by)
            text.append(f"{contact.side}'s {contact.piece} is attacked by {attackers} and guarded by {guards}.{pinned}")
    loose = []
    for side in ("White", "Black"):
        names = [
            c.piece for c in found
            if c.side == side and not c.attacked_by and not c.guarded_by and not c.piece.startswith("K")
        ]
        if names:
            loose.append(f"{side}'s {', '.join(names)}")
    return text + ([f"Not attacked and not guarded: {'; '.join(loose)}."] if loose else [])


def board_fields(board: chess.Board) -> dict:
    return {
        "fen": board.fen(),
        "white": pieces(board, chess.WHITE),
        "black": pieces(board, chess.BLACK),
        "contacts": contacts(board),
        "check": board.is_check(),
    }


def difficulty_text(board: chess.Board, difficulty: Difficulty) -> str:
    if difficulty.game_over:
        return _over_text(board)
    return "\n".join([difficulty.explanation] + _claim_text(difficulty))


def explain(difficulty: Difficulty) -> str:
    move, searched = difficulty.move, f"searched to depth {difficulty.depth}"
    if difficulty.result == "not rated" and difficulty.lead is None:
        text = (
            f"How hard {move} is to find is not rated, because no move is clearly best: "
            f"two searches ended with different best moves ({searched})."
        )
    elif difficulty.result == "not rated":
        text = (
            f"How hard {move} is to find is not rated, because no move is clearly best: "
            f"the best two are {difficulty.lead:.1f} points of win chance apart ({searched})."
        )
    elif difficulty.result == "not settled":
        text = f"{difficulty.engine} does not settle on {move}: it ends with {difficulty.best_move} ({searched})."
    else:
        text = (
            f"{difficulty.engine} keeps {move} as its best move from depth {difficulty.settled_at_depth} on "
            f"({searched}). "
            "A higher depth means a move that is harder to find. This rates the move, not a player."
        )
    return text


def info_text(info: EngineInfo) -> str:
    if info.repeatable:
        again = "gets the same answer every time, unless the time runs out"
    else:
        again = "can get another answer, because of the threads"
    return (
        f"{info.engine}, with {info.threads} thread(s) and {info.memory_mb} MB of memory. "
        f"Depth 1 to {info.max_depth}, {info.default_depth} if not given. At most {info.max_time_ms} ms per search "
        f"and {info.max_lines} lines. The same question by depth {again}."
    )


def _numbers(score: Score) -> str:
    if score.centipawns is None:
        return f"{score.win_percent:.1f}% win chance"
    return f"{score.centipawns:+d} centipawns, {score.win_percent:.1f}% win chance"


def _over_text(board: chess.Board) -> str:
    result = ended(board)
    if result == "checkmate":
        return f"The game is over: checkmate, {name(not board.turn)} has won."
    return f"The game is over: draw by {result}."


def _claim_text(position: Position) -> list[str]:
    if position.draw_claim and not position.game_over:
        return [f"A draw can be claimed: {position.draw_claim}."]
    return []
