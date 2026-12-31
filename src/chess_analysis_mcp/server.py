"""The tools that the server offers."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial
from importlib.metadata import version
from inspect import getdoc
from pathlib import Path
from typing import Annotated, Any

import chess
from chess.engine import Cp, Mate, Score
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.mcpserver.tools import Tool
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import BaseModel, BeforeValidator, Field, ValidationError

from chess_analysis_mcp import answers
from chess_analysis_mcp.answers import Analysis, Board, ComparedMove, Comparison, Difficulty, EngineInfo, IllegalMove
from chess_analysis_mcp.board import ended, read_move, read_position
from chess_analysis_mcp.engine import Engine, settled_at
from chess_analysis_mcp.install import find_stockfish
from chess_analysis_mcp.scores import describe, win_percent

DEFAULT_DEPTH = 16
MAX_LINES = 5
MAX_COMPARED = 5
MAX_PLAYED = 1000  # half-moves; longer than any known game
HARDNESS_DEPTH = 12  # beyond it, Stockfish rarely changes its mind about a clearly best move
CLEAR_LEAD = 10  # points of win chance by which a move must beat the next one to be clearly best
VERSION = version("chess-analysis-mcp")
INSTRUCTIONS = (
    "Checked facts about chess positions, from Stockfish and the rules of chess. Use them instead of calculating "
    "yourself, and check every line of your own with play_moves before you mention it. "
    "Before you say what attacks or guards a piece, look it up: in after_move and after_reply for a move and its "
    "reply, with play_moves for any other position. Not for games in progress."
)


def _no_yes_or_no(value: Any) -> Any:
    if isinstance(value, bool):  # Python would read true as 1
        raise ValueError("a number is needed")
    return value


Number = BeforeValidator(_no_yes_or_no)
MoveText = Annotated[str, Field(max_length=10)]
PositionText = Annotated[
    str,
    Field(
        description="The position to start from: `startpos`, or a full FEN with side to move, castling rights and "
        "en passant square, such as `r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3`. "
        "Copy a FEN, do not write it from memory. If you know the moves, use startpos and the moves instead",
        max_length=120,
    ),
]
Played = Annotated[
    list[MoveText],
    Field(
        description="Moves already played from `position`, of both sides in order, as Nf3 or g1f3. The question is "
        "then about the board after them. Give them if you know them: a draw by repetition cannot be seen without them",
        max_length=MAX_PLAYED,
    ),
]


@dataclass(frozen=True)
class Settings:
    """What the person who starts the server decides. No tool can change it."""

    engine: Path | None = None  # to be looked for
    threads: int = 1
    memory_mb: int = 64
    max_depth: int = 25
    max_time_ms: int = 30_000

    @property
    def default_depth(self) -> int:
        return min(DEFAULT_DEPTH, self.max_depth)


class StrictTool(Tool):
    """Refuses arguments that the tool does not have, and says briefly what is wrong with the others."""

    async def run(self, arguments: dict[str, Any], *args, **kwargs) -> Any:
        options = self.parameters["properties"]
        for argument in arguments:
            if argument not in options:
                known = ", ".join(options) or "none"
                raise ToolError(f"{argument[:40]} is not an option of {self.name}. Its options: {known}.")
        try:
            return await super().run(arguments, *args, **kwargs)
        except ToolError as error:
            if not isinstance(error.__cause__, ValidationError):
                raise
            problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.__cause__.errors()[:3]]
            raise ToolError(f"{'; '.join(problems)}.") from error.__cause__


def create_server(settings: Settings) -> MCPServer:
    engine = Engine(partial(find_stockfish, settings.engine), settings.threads, settings.memory_mb)
    longest = settings.max_time_ms / 1000

    Depth = Annotated[
        int | None,
        Number,
        Field(
            description=f"Search depth in half-moves. Leave it out for the usual {settings.default_depth}. Deeper is "
            "more reliable and slower. Scores from different depths should not be compared",
            ge=1,
            le=settings.max_depth,
        ),
    ]
    Time = Annotated[
        int | None,
        Number,
        Field(
            description="Search time in milliseconds, instead of depth. Asking again can give another answer, so "
            "prefer depth",
            ge=1,
            le=settings.max_time_ms,
        ),
    ]
    Lines = Annotated[
        int,
        Number,
        Field(
            description="How many different first moves to show, best first. Use 2 or more to see whether there are "
            "good alternatives",
            ge=1,
            le=MAX_LINES,
        ),
    ]
    Candidates = Annotated[
        list[MoveText],
        Field(
            description="The moves to compare, as Nf3 or g1f3. Each is an alternative for the side to move, not one "
            "after the other. The best move is added by itself",
            min_length=1,
            max_length=MAX_COMPARED,
        ),
    ]

    Line = Annotated[
        list[MoveText],
        Field(
            description="Moves to play from `position`, of both sides in order, as Nf3 or g1f3. Leave it out to see "
            "the position itself",
            max_length=MAX_PLAYED,
        ),
    ]

    async def analyse(
        position: PositionText, played: Played = [], depth: Depth = None, time_ms: Time = None, lines: Lines = 1
    ) -> Annotated[CallToolResult, Analysis]:
        """Find the best lines in a chess position, with scores. Give depth or time_ms, not both.

        For the best move, the plan and who is better. To judge a certain move, use compare_moves.
        A score is a judgement and not a count of material. A line is best play, not what happened in the game, and it
        can stop in the middle of an exchange, so do not count material at its end.
        """
        if depth and time_ms:
            raise ToolError("Give either depth or time_ms, not both.")
        board = read_position(position, played)
        fields = answers.position_fields(board) | {"lines_requested": lines}
        if fields["game_over"]:
            analysis = Analysis(**fields, lines=[], depth=0, stopped_early=False, engine=None)
        else:
            if time_ms:
                search = await engine.search(board, seconds=time_ms / 1000, lines=lines)
            else:
                search = await engine.search(
                    board, depth=depth or settings.default_depth, seconds=longest, lines=lines
                )
            analysis = Analysis(
                **fields,
                lines=answers.lines_of(board, search),
                depth=search.depth,
                stopped_early=search.stopped_early,
                engine=search.engine,
            )
        return _answer(analysis, answers.analysis_text(board, analysis))

    async def compare_moves(
        position: PositionText, moves: Candidates, played: Played = [], depth: Depth = None
    ) -> Annotated[CallToolResult, Comparison]:
        """Compare moves in a chess position with each other and with the best move: score, loss and best reply.

        For how good or bad a move is, and why. Give the position before the move.
        All scores are for the side that is choosing. Take what a move attacks or guards from `after_move` and
        `after_reply`.
        """
        board = read_position(position, played)
        fields = answers.position_fields(board)
        if fields["game_over"]:
            comparison = Comparison(**fields, best_move=None, moves=[], stopped_early=False, engine=None)
            return _answer(comparison, answers.comparison_text(board, comparison))

        candidates = list(dict.fromkeys(read_move(board, text) for text in moves))
        # Every move gets a search of its own, so that its score does not depend on the others asked about.
        ask = partial(
            engine.search, board, depth=depth or settings.default_depth, seconds=longest / (1 + len(candidates))
        )
        searches = [await ask()]
        best = searches[0].lines[0]["pv"][0]
        for move in candidates:
            if move != best and not _ends_game(board, move):
                searches.append(await ask(only=move))
        found = {search.lines[0]["pv"][0]: search.lines[0] for search in searches}
        top = _compared(board, best, found, None)
        comparison = Comparison(
            **fields,
            best_move=top,
            moves=[_compared(board, move, found, top) for move in candidates],
            stopped_early=any(search.stopped_early for search in searches),
            engine=searches[0].engine,
        )
        return _answer(comparison, answers.comparison_text(board, comparison))

    def play_moves(position: PositionText, moves: Line = []) -> Annotated[CallToolResult, Board]:
        """Play moves (or none) on a chess board and show the position, with what attacks and guards each piece.

        Says which move is illegal, and why. Uses no engine. Use it before you say anything about a position later in a
        line: where a piece stands, what it attacks or guards, whether a file is open.
        """
        board = read_position(position, [])
        start, illegal = board.copy(), None
        for number, text in enumerate(moves, 1):
            try:
                board.push(read_move(board, text))
            except ToolError as error:
                illegal = IllegalMove(number=number, move=text, reason=str(error))
                break
        answer = Board(
            **answers.position_fields(board),
            **answers.board_fields(board),
            **answers.both_notations(start, board.move_stack),
            illegal_move=illegal,
        )
        return _answer(answer, answers.board_text(board, answer))

    async def how_hard(
        position: PositionText,
        move: Annotated[MoveText, Field(description="The move to rate, as Nf3 or g1f3")],
        played: Played = [],
    ) -> Annotated[CallToolResult, Difficulty]:
        """Say how hard a chess move is to find: the depth from which Stockfish keeps it as its best move.

        Only for how hard a move was to see. "not settled" does not mean that the move is bad: ask compare_moves.
        """
        board = read_position(position, played)
        fields = answers.position_fields(board)
        if fields["game_over"]:
            nothing = dict.fromkeys(set(Difficulty.model_fields) - set(fields)) | {"depth": 0}
            difficulty = Difficulty(**fields, **nothing)
            return _answer(difficulty, answers.difficulty_text(board, difficulty))

        chosen = read_move(board, move)
        ask = partial(engine.search, board, depth=HARDNESS_DEPTH, seconds=longest / 2, one_thread=True)
        # Two searches, because looking for the second-best move as well would change how the first one goes.
        searches = []
        for lines in (1, 2):
            searches.append(await ask(lines=lines))
            if searches[-1].stopped_early:
                raise ToolError(f"The time limit ended the search before depth {HARDNESS_DEPTH}. There is no rating.")
        search, two_best = searches
        settled = settled_at(search.best_moves, chosen)
        best = search.lines[0]["pv"][0]
        agreed = best == two_best.lines[0]["pv"][0]  # if not, the lead belongs to another move
        lead = _lead(two_best.lines) if agreed else None
        if not agreed or (lead is not None and lead < CLEAR_LEAD):
            result, settled = "not rated", None
        else:
            result = "settled" if settled else "not settled"
        difficulty = Difficulty(
            **fields,
            move=board.san(chosen),
            move_uci=chosen.uci(),
            result=result,
            settled_at_depth=settled,
            best_move=board.san(best),
            best_move_uci=best.uci(),
            lead=None if lead is None else round(lead, 1),
            explanation=None,
            depth=search.depth,
            engine=search.engine,
        )
        difficulty.explanation = answers.explain(difficulty)
        return _answer(difficulty, answers.difficulty_text(board, difficulty))

    async def engine_info() -> Annotated[CallToolResult, EngineInfo]:
        """Name the chess engine and its version, and the limits and settings in use."""
        info = EngineInfo(
            engine=await engine.name(),
            server_version=VERSION,
            threads=settings.threads,
            memory_mb=settings.memory_mb,
            default_depth=settings.default_depth,
            max_depth=settings.max_depth,
            max_time_ms=settings.max_time_ms,
            max_lines=MAX_LINES,
            repeatable=settings.threads == 1,
        )
        return _answer(info, answers.info_text(info))

    @asynccontextmanager
    async def lifespan(_: MCPServer) -> AsyncGenerator[None]:
        try:
            yield
        finally:
            await engine.close()

    tools = [_tool(function) for function in (analyse, compare_moves, play_moves, how_hard, engine_info)]
    return MCPServer(
        "chess-analysis-mcp",
        version=VERSION,
        instructions=INSTRUCTIONS,
        tools=tools,
        lifespan=lifespan,
        log_level="WARNING",
    )


def _tool(function) -> Tool:
    hints = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
    tool = StrictTool.from_function(function, description=getdoc(function), annotations=hints)
    tool.parameters["additionalProperties"] = False
    return tool


def _answer(data: BaseModel, text: str) -> CallToolResult:
    content = [TextContent(type="text", text=text)]
    return CallToolResult(content=content, structured_content=data.model_dump(mode="json"))


def _lead(lines: list) -> float | None:
    """Return the points of win chance between the best two lines."""
    if len(lines) < 2:
        return None
    first, second = (_exact_win_percent(info["score"].relative) for info in lines)
    return first - second


def _exact_win_percent(score: Score) -> float:
    if score.is_mate():
        return 100.0 if score.mate() > 0 else 0.0
    return win_percent(score.score())


def _ends_game(board: chess.Board, move: chess.Move) -> str | None:
    after = board.copy()
    after.push(move)
    return ended(after)


def _compared(board: chess.Board, move: chess.Move, found: dict, best: ComparedMove | None) -> ComparedMove:
    """Describe a move from its own search, or from the rules alone if it ends the game."""
    end = _ends_game(board, move)
    if end:
        score: Score = Mate(1) if end == "checkmate" else Cp(0)
        reply, depth = None, 0
    else:
        info = found[move]
        score, depth = info["score"].relative, info["depth"]
        reply = info["pv"][1] if len(info["pv"]) > 1 else None
    fields = describe(score, board.turn)
    if end and end != "checkmate":
        fields["verdict"] = f"Draw by {end}"
    after = board.copy(stack=False)
    san = after.san_and_push(move)

    losses = {"centipawn_loss": 0, "win_percent_loss": 0.0}
    if best:
        # A move can score a little above the engine's choice when it is searched alone. That is no loss either.
        losses["win_percent_loss"] = max(0.0, round(best.win_percent - fields["win_percent"], 1))
        known = best.centipawns is not None and fields["centipawns"] is not None
        losses["centipawn_loss"] = max(0, best.centipawns - fields["centipawns"]) if known else None
    compared = ComparedMove(
        **fields,
        **losses,
        loss="",
        move=san,
        move_uci=move.uci(),
        best_reply=after.san(reply) if reply else None,
        best_reply_uci=reply.uci() if reply else None,
        depth=depth,
        **answers.facts_fields(board, move, reply),
    )
    compared.loss = answers.loss_text(best or compared, compared)
    return compared
