# chess-analysis-mcp

An MCP server that lets a language model ask [Stockfish](https://stockfishchess.org) about chess positions. Models talk well about chess and calculate it badly; this server gives them checked facts.

- **Hard to misread.** Every answer says in words who is better, whose side the numbers are for, and names mates and draws. Moves come as `Nf3` and as `g1f3`.
- **Repeatable.** The same question by depth gets the same answer, whatever was asked before.
- **Full strength.** There is no setting that weakens the engine.
- **Local.** Positions stay on your computer. The only use of the network is the download below, if you ask for it.

**It is not for games in progress.** Using an engine during a game is cheating on nearly every chess site, and the server cannot tell whether a game is still being played.

## Install

You need Python 3.11 or newer.

```
python3 -m venv .venv
.venv/bin/pip install chess-analysis-mcp
```

On Windows, write `.venv\Scripts\` instead of `.venv/bin/`, here and below.

Stockfish is found in this order:

1. the program given with `--engine`
2. a `stockfish` on the system path
3. the one that this command downloads: `.venv/bin/chess-analysis-mcp --install-stockfish`

The download is the official Stockfish 19 for Linux, macOS or Windows (about 100 MB). It is only installed if its checksum is right.

## Connect a client

Clients that start local servers have a configuration like this one. Use the full path of `chess-analysis-mcp` on your computer:

```json
{
  "mcpServers": {
    "chess": {
      "command": "/path/to/.venv/bin/chess-analysis-mcp",
      "args": []
    }
  }
}
```

With [uv](https://docs.astral.sh/uv/) there is nothing to install first: use `"command": "uvx"` and `"args": ["chess-analysis-mcp"]`. To download Stockfish, run `uvx chess-analysis-mcp --install-stockfish`.

To use your own Stockfish: `"args": ["--engine", "/path/to/stockfish"]`.

Then ask, for example: "After 1. e4 e5 2. Nf3, how bad is Qh4, and why?"

## Tools

| Tool | Question | Input |
|---|---|---|
| `analyse` | What are the best lines here? | `position`, `played`, `depth` or `time_ms`, `lines` (1 to 5) |
| `compare_moves` | How good are these moves, and what is the best reply to each? | `position`, `played`, `moves` (1 to 5), `depth` |
| `play_moves` | Is this line legal, what is on the board after it, and what attacks and guards each piece? Uses no engine | `position`, `moves` |
| `how_hard` | How hard is this move to find? | `position`, `played`, `move` |
| `engine_info` | Which engine and limits are in use? | |

- `position` is a FEN, or `startpos`. The FEN must say whose move it is, the castling rights and the en passant square.
- `played` are moves already played from it. Give them if you have them: a repetition cannot be seen in a FEN.
- Moves can be written as `Nf3` or `g1f3`.
- Without `depth` or `time_ms`, the search goes to depth 16.

## Reading the answers

- `centipawns`, `mate_in` and `win_percent` are from the view of the side to move. `verdict` says the same in words.
- `win_percent` is `100 / (1 + exp(-0.00368208 * centipawns))`, with centipawns limited to ±1000. The formula is the one Lichess uses. It is an estimate, not a promise.
- `depth` is the depth really reached. If the time limit ended the search, `stopped_early` is true, and asking again can give another answer.
- `compare_moves` searches every move on its own, so a move's score does not depend on which others you ask about. A move that scores as well as the engine's choice, or slightly better, has a loss of 0. In a decided game `win_percent_loss` can be 0 although the move is worse; the words then name the loss in centipawns or moves to mate.
- `how_hard` searches the position to depth 12, always with one thread, and gives the first depth from which the move stays Stockfish's best. The answer is "not settled" if another move is best at the end, and "not rated" if no move is clearly best: the best move leads the next one by less than 10 points of win chance, or two searches end with different best moves. It is a rough measure of the move, not of a player.
- `after_move` and `after_reply` say in words what a move and the best reply to it change on the board: what the moved piece attacks and guards, what attacks and guards it, which lines open, and what is attacked and not guarded. They come from the rules alone, not from the engine.
- `contacts` lists what attacks and guards each piece directly. A piece behind another on the same line is not counted. A `pinned` piece shields its king, so it is listed as a guard but may be unable to take back.
- Lines stop where the search stopped, sometimes in the middle of an exchange. Do not count material at their end.
- Another version of Stockfish can prefer another move, so answers name the version.

## Settings and limits

They belong to whoever starts the server. No tool can change them.

| Option | Default | |
|---|---|---|
| `--engine PATH` | | the Stockfish program |
| `--threads N` | 1 | with more, the same question can get another answer |
| `--memory-mb N` | 64 | memory for the search |
| `--max-depth N` | 25 | highest depth a question may ask for. `how_hard` always uses 12 |
| `--max-time-ms N` | 30000 | longest search. `compare_moves` and `how_hard` share it between their searches |

One search runs at a time; other questions wait. Chess960 and other variants are not supported.

## Development

In the folder of this repository:

```
python3 -m venv .venv
.venv/bin/pip install -e '.[dev]'
STOCKFISH=/path/to/stockfish .venv/bin/pytest
```

Without `STOCKFISH`, the tests that need a real engine are skipped.

[CONTRIBUTING.md](https://github.com/sudeepgupta90/chess-analysis-mcp/blob/main/CONTRIBUTING.md) says how to propose a change and how releases are made.

## Licence

GPL-3.0-or-later, see [LICENSE](https://github.com/sudeepgupta90/chess-analysis-mcp/blob/main/LICENSE). Stockfish is a separate program under the GPL-3.0.
