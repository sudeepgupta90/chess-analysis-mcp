"""The command that starts the server, or installs Stockfish."""

import argparse
import os
import signal
import sys
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError

from chess_analysis_mcp.install import install_stockfish
from chess_analysis_mcp.server import Settings, create_server


def main(arguments: list[str] | None = None) -> None:
    options = _parser().parse_args(arguments)
    if options.install_stockfish:
        try:
            print(f"Installed {install_stockfish()}")
        except ToolError as error:
            sys.exit(str(error))
        return
    settings = Settings(
        engine=options.engine,
        threads=options.threads,
        memory_mb=options.memory_mb,
        max_depth=options.max_depth,
        max_time_ms=options.max_time_ms,
    )
    # Ctrl-C ends the process at once. Python's own way would wait for a last line of input. Stockfish ends by itself
    # when nobody is left to talk to it.
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    create_server(settings).run()


def _parser() -> argparse.ArgumentParser:
    usual = Settings()
    parser = argparse.ArgumentParser(
        prog="chess-analysis-mcp",
        description="An MCP server for chess positions, with Stockfish. It talks over standard input and output, "
        "so an MCP client should start it. Not for games in progress.",
    )
    parser.add_argument("--install-stockfish", action="store_true", help="download the official Stockfish, then end")
    parser.add_argument("--engine", type=Path, metavar="PATH", help="the Stockfish program to use")
    parser.add_argument(
        "--threads", type=_between(1, os.cpu_count() or 1), default=usual.threads, metavar="N",
        help="engine threads. With more than 1, the same question can get another answer (default: %(default)s)",
    )  # fmt: skip
    parser.add_argument(
        "--memory-mb", type=_between(1, 65536), default=usual.memory_mb, metavar="N",
        help="memory for the engine's search (default: %(default)s)",
    )  # fmt: skip
    parser.add_argument(
        "--max-depth", type=_between(1, 100), default=usual.max_depth, metavar="N",
        help="the highest depth a question may ask for (default: %(default)s)",
    )  # fmt: skip
    parser.add_argument(
        "--max-time-ms", type=_between(1, 600_000), default=usual.max_time_ms, metavar="N",
        help="the longest search (default: %(default)s)",
    )  # fmt: skip
    return parser


def _between(low: int, high: int):
    def number(text: str) -> int:
        if not text.isdecimal() or not low <= int(text) <= high:
            raise argparse.ArgumentTypeError(f"must be a whole number from {low} to {high}")
        return int(text)

    return number
