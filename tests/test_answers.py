import pytest

from chess_analysis_mcp.answers import ComparedMove, loss_text


def move(centipawns=None, mate_in=None, win_percent=100.0, centipawn_loss=None, win_percent_loss=0.0):
    rest = dict(loss="", verdict="", move="", move_uci="", best_reply=None, best_reply_uci=None, depth=1)
    return ComparedMove(
        centipawns=centipawns,
        mate_in=mate_in,
        win_percent=win_percent,
        centipawn_loss=centipawn_loss,
        win_percent_loss=win_percent_loss,
        after_move="",
        after_reply=None,
        **rest,
    )


@pytest.mark.parametrize(
    "best, other, text",
    [
        (move(50), move(-50, win_percent_loss=9.2, centipawn_loss=100), "loses 9.2 points of win chance"),
        (move(50), move(50, centipawn_loss=0), "loses nothing"),
        (move(2416), move(1546, centipawn_loss=870), "loses 870 centipawns, too little to change the win chance"),
        (move(mate_in=2), move(mate_in=5), "mates 3 moves later"),
        (move(mate_in=2), move(mate_in=2), "loses nothing"),
        (move(mate_in=-4), move(mate_in=-2), "gets mated 2 moves sooner"),
        (move(mate_in=-4), move(mate_in=-3), "gets mated 1 move sooner"),
        (move(mate_in=-4), move(mate_in=-5), "loses nothing"),
    ],
)
def test_says_what_a_move_loses(best, other, text):
    assert loss_text(best, other) == text
