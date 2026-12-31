"""Turn an engine score into numbers and words that are hard to misread."""

import math

import chess
from chess.engine import Score

from chess_analysis_mcp.board import name

MAX_CENTIPAWNS = 1000  # beyond ten pawns, more makes no difference to the chance


def win_percent(centipawns: int) -> float:
    """The formula and its constant come from Lichess, which fitted them to games of its players."""
    limited = max(-MAX_CENTIPAWNS, min(MAX_CENTIPAWNS, centipawns))
    return 100 / (1 + math.exp(-0.00368208 * limited))


def describe(score: Score, mover: chess.Color) -> dict:
    """Return the fields of an answer for a score from the view of `mover`, the side to move."""
    mate = score.mate()
    if mate is not None:
        winner = name(mover if mate > 0 else not mover)
        return {
            "centipawns": None,
            "mate_in": mate,
            "win_percent": 100.0 if mate > 0 else 0.0,
            "verdict": f"{winner} mates in {abs(mate)}",
        }
    centipawns = score.score()
    pawns = f"{abs(centipawns) / 100:.1f}"
    if pawns == "0.0":
        verdict = "The position is about equal"
    else:
        better = name(mover if centipawns > 0 else not mover)
        verdict = f"{better} is better by {pawns} pawn{'' if pawns == '1.0' else 's'}"
    return {
        "centipawns": centipawns,
        "mate_in": None,
        "win_percent": round(win_percent(centipawns), 1),
        "verdict": verdict,
    }
