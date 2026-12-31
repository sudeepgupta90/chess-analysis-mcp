"""Run one Stockfish process and ask it one question at a time."""

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import chess
import chess.engine
from mcp.server.mcpserver.exceptions import ToolError

PATIENCE = 15  # seconds beyond the search itself, for starting and stopping
# More seconds for each MB of memory. Stockfish clears it when it starts and again before a search, so this expects
# at least 1 GB/s, which is slow for a computer with much memory.
PATIENCE_PER_MB = 2 / 1000
DEEPEST = 200  # for a search limited by time alone; Stockfish itself ends at 245

logger = logging.getLogger(__name__)


@dataclass
class Search:
    """What a search has found: only depths that are finished, and no provisional scores."""

    expected: int  # lines per depth
    engine: str = ""  # name and version
    stopped_early: bool = False
    depth: int = 0
    by_depth: dict[int, dict[int, chess.engine.InfoDict]] = field(default_factory=dict)

    def add(self, info: chess.engine.InfoDict) -> None:
        if not info.get("pv") or "score" not in info or info.get("lowerbound") or info.get("upperbound"):
            return
        lines = self.by_depth.setdefault(info["depth"], {})
        # Long searches repeat old lines in a new order, so a finished depth stays as it is.
        if len(lines) < self.expected:
            lines[info.get("multipv", 1)] = info
            if len(lines) == self.expected:
                self.depth = max(self.depth, info["depth"])

    @property
    def lines(self) -> list[chess.engine.InfoDict]:
        """The lines of the deepest finished depth, best first."""
        return [info for _, info in sorted(self.by_depth[self.depth].items())]

    @property
    def best_moves(self) -> dict[int, chess.Move]:
        """The best move at each finished depth."""
        return {
            depth: lines[1]["pv"][0]
            for depth, lines in sorted(self.by_depth.items())
            if len(lines) == self.expected
        }


def settled_at(best_moves: dict[int, chess.Move], move: chess.Move) -> int | None:
    """Return the first depth from which `move` stays the best, or None if it is not the best at the end."""
    settled = None
    for depth in sorted(best_moves, reverse=True):
        if best_moves[depth] != move:
            break
        settled = depth
    return settled


class Engine:
    """Starts Stockfish at the first question, and again after a crash."""

    def __init__(self, find: Callable[[], Path], threads: int = 1, memory_mb: int = 64):
        self._find = find
        self._options = {"Threads": threads, "Hash": memory_mb}
        self._memory_mb = memory_mb
        self._lock = asyncio.Lock()
        self._transport: asyncio.SubprocessTransport | None = None
        self._protocol: chess.engine.UciProtocol | None = None
        self._ready = False  # started and set up

    async def name(self) -> str:
        async with self._lock:
            return await self._answer(self._start(), self._patience())

    async def search(
        self,
        board: chess.Board,
        *,
        seconds: float,
        depth: int | None = None,
        lines: int = 1,
        only: chess.Move | None = None,
        one_thread: bool = False,
    ) -> Search:
        """Search to `depth`, or for as long as `seconds` allows. With `only`, look at no other first move."""
        search = Search(1 if only else min(lines, board.legal_moves.count()))
        async with self._lock:
            question = self._search(search, board, seconds, depth, only, one_thread)
            await self._answer(question, seconds + self._patience())
        return search

    def _patience(self) -> float:
        return PATIENCE + PATIENCE_PER_MB * self._memory_mb

    async def _search(self, search, board, seconds, depth, only, one_thread) -> None:
        search.engine = await self._start()
        analysis = await self._protocol.analysis(
            board,
            chess.engine.Limit(depth=depth or DEEPEST),
            multipv=search.expected,
            game=object(),  # python-chess clears the engine's memory only when this changes
            root_moves=[only] if only else None,
            options={"Threads": 1} if one_thread else {},  # for this search only
        )
        with analysis:  # stops the search on the way out, also when cancelled
            try:
                async with asyncio.timeout(seconds):
                    async for info in analysis:
                        search.add(info)
            except TimeoutError:
                search.stopped_early = True
                # What Stockfish reports after being stopped can belong to an unfinished depth, so none of that is
                # read. Only if the time was too short for a single depth does the search go on until there is one.
                while not search.depth and (info := await analysis.next()):
                    search.add(info)
        if not search.depth:
            raise chess.engine.EngineError("the search ended without a result")

    async def _start(self) -> str:
        """Make sure that Stockfish runs, and return its name and version."""
        if not self._ready or self._protocol.returncode.done():
            await self.close()
            path = self._find()
            self._transport, self._protocol = await chess.engine.UciProtocol.popen(str(path))
            try:
                await self._protocol.initialize()
                await self._protocol.configure(self._options)
                await self._protocol.ping()
            except BaseException:  # also when cancelled
                self._transport.close()
                raise
            self._ready = True
        return self._protocol.id.get("name", "unknown engine")

    async def _answer(self, question, seconds: float):
        """Wait for the engine. If it fails, end it, so that the next question starts a new one."""
        try:
            async with asyncio.timeout(seconds):
                return await question
        except TimeoutError as error:
            await self.close()
            raise ToolError("Stockfish did not answer and was ended. Ask again: that starts it anew.") from error
        except chess.engine.EngineError as error:
            logger.warning("Stockfish failed: %s", error)
            await self.close()
            raise ToolError("Stockfish stopped unexpectedly. Ask again: that starts it anew.") from error
        except OSError as error:
            logger.warning("Stockfish could not be started: %s", error)
            await self.close()
            raise ToolError(
                "Stockfish could not be started. Ask the user to check the program that the server is set to use."
            ) from error

    async def close(self) -> None:
        """End the process. Killing it is safe, because Stockfish keeps nothing on disk."""
        transport, protocol = self._transport, self._protocol
        self._transport = self._protocol = None
        self._ready = False
        if protocol:
            transport.close()
            await asyncio.wait([protocol.returncode], timeout=2)
