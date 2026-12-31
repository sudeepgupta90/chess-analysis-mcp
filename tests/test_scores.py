import chess
import pytest
from chess.engine import Cp, Mate

from chess_analysis_mcp.scores import describe, win_percent


@pytest.mark.parametrize(
    "score, mover, expected",
    [
        (Cp(140), chess.WHITE, (140, None, 62.6, "White is better by 1.4 pawns")),
        (Cp(140), chess.BLACK, (140, None, 62.6, "Black is better by 1.4 pawns")),
        (Cp(-140), chess.WHITE, (-140, None, 37.4, "Black is better by 1.4 pawns")),
        (Cp(-140), chess.BLACK, (-140, None, 37.4, "White is better by 1.4 pawns")),
        (Cp(100), chess.WHITE, (100, None, 59.1, "White is better by 1.0 pawn")),
        (Cp(4), chess.BLACK, (4, None, 50.4, "The position is about equal")),
        (Mate(3), chess.BLACK, (None, 3, 100.0, "Black mates in 3")),
        (Mate(-3), chess.BLACK, (None, -3, 0.0, "White mates in 3")),
    ],
)
def test_describes_a_score_from_the_view_of_the_side_to_move(score, mover, expected):
    assert tuple(describe(score, mover).values()) == expected


def test_win_percent_is_symmetrical_and_stops_growing_at_ten_pawns():
    assert win_percent(0) == 50
    assert win_percent(300) + win_percent(-300) == pytest.approx(100)
    assert win_percent(1000) == win_percent(5000) == pytest.approx(97.5, abs=0.1)
