# What a Stockfish MCP server should do

Status: draft for review. Nothing is built yet.

This is the generic specification. It assumes nothing about any one app. What the first user, gambit-ai, needs on top is in [spec_chess_learner.md](spec_chess_learner.md).

## The idea in one minute

Language models talk well about chess and calculate it badly. Stockfish calculates very well and cannot talk. An MCP server connects them:

```
Claude or another MCP client  <-- MCP, JSON messages -->  this server  <-- UCI, lines of text -->  Stockfish
```

- **UCI** is the text protocol that chess engines speak: "here is a position", "search to depth 16", "best move d2d5".
- **MCP** is the protocol through which a model's app finds tools and calls them.
- **The server** translates. Its real value is in what plain translation gets wrong: whose side a score is for, whether a move is legal, and whether the same question gets the same answer twice.

## Who it is for

- People who ask a model about a position, a move or a line.
- Chess apps that need checked facts for a model to explain.
- Agents that must not invent moves.

## Principles

1. **Facts, not opinions.** Return what the engine and the rules of chess say. Explaining is the model's job.
2. **Hard to misread.** Say who is better in words, and name mates and draws. Give moves as people write them (`Nf3`) as well as in engine form (`g1f3`).
3. **Repeatable.** With the same engine and settings, the same depth question gets the same answer, whatever was asked before.
4. **Full strength.** Weakened play never touches analysis.
5. **Local and private.** Positions stay on the computer.
6. **Small.** A few clear tools. Every tool description takes up room in the model's context.

## Tools

### Version 1

| Tool | Input | Output |
|---|---|---|
| `analyse` | position, `depth` or `time_ms`, `lines` (1 to 5) | The best lines, each with its score, and the depth reached |
| `compare_moves` | position, 1 to 5 moves, `depth` | For each move: score, loss against the best move, best reply |
| `play_moves` | position, list of moves | Position afterwards, pieces on their squares, check, checkmate, stalemate, draws. For an illegal move: which one, and why |
| `engine_info` | nothing | Engine name and version, limits and settings in use |

`play_moves` needs no engine. It is there because models lose track of the board, and a legality check is the cheapest protection against invented lines.

### Version 2

| Tool | What it adds |
|---|---|
| `how_hard` | The depth from which Stockfish keeps a move as its best: a rough measure of how hard it is to find |
| `analyse_game` | Scores for every move of a PGN. Slow, so it needs progress messages and cancelling |

### Perhaps later

- `play`: a move at limited strength, for casual games. Off by default and in a separate engine process, so that its Elo setting cannot reach the analysis.
- Endgame tablebases, Chess960, other UCI engines, HTTP for remote use.

### Not planned

Opening books, tactic names, coaching advice, downloading games, user accounts, board pictures.

## Input

- A position is a FEN, or `startpos`, with an optional list of moves played from it. The moves matter: repetition cannot be seen from a FEN alone.
- Moves are accepted as `Nf3` or `g1f3`.
- Exactly one limit: depth or time. Neither means depth 16.
- Every value has a limit, checked before the engine is asked.

## Output

Each result has structured data and a short text saying the same. For one line of `analyse`:

| Field | Meaning |
|---|---|
| `centipawns` | Hundredths of a pawn, from the view of the side to move. Empty if there is a forced mate |
| `mate_in` | Moves to a forced mate. Negative if the side to move is mated |
| `win_percent` | From `centipawns`, with the formula named in the docs. An estimate for strong play, not a promise |
| `verdict` | In words: "White is better by 1.4 pawns", "Black mates in 3" |
| `moves`, `moves_uci` | The line in both notations |
| `depth` | Depth really reached |

Also returned: side to move, engine version, and `stopped_early` if the time limit ended the search.

A finished game is not an error. The answer says "checkmate" or "stalemate" and runs no search.

## Behaviour that is easy to get wrong

| Trap | Why it matters | Rule |
|---|---|---|
| Whose score is it? | UCI scores are for the side to move. A mix-up turns winning into losing | State the side in the data and in the text |
| Engine memory | Stockfish remembers earlier searches. In a test on 100 positions chosen because their best move changes with depth, 42 answers at depth 3 changed when depth 14 was asked first | Clear the memory before each question |
| Several threads | With 4 threads and a clean memory, 4 of 100 repeated questions gave another best move, and 97 another score | One thread by default |
| Limited strength | In 8 of 100 positions, analysis with Elo 1320 left on gave another best move | No strength setting in any analysis tool |
| Provisional scores | During a search the engine reports bounds that are not yet results | Ignore bounds and return finished depths |
| Unfinished trades | A line can stop in the middle of an exchange and look like won material | Return the score, and never count material from a cut line |
| Number of lines | Asking for more lines slows the search and can change its result | Report `lines` with the answer |
| Engine versions | Another Stockfish may prefer another move | Always return the version |

The numbers come from tests with Stockfish 19 on one laptop. They show the direction, not exact rates.

## Speed and limits

One middlegame position, three lines, one thread, one laptop: 0.4 s at depth 12, 3 s at depth 18, 10 s at depth 22.

- Depth 1 to 25, default 16. Time at most 30 s per search, then return what is known.
- One search at a time per engine; further requests wait. If the client cancels, the search stops.
- The engine starts at the first question, not before. If it crashes, that request fails with a clear message and the next one starts a new engine. No engine process stays behind when the server ends.

## Being a good MCP server

- Talks over standard input and output, which is how desktop clients start local servers. Nothing but protocol messages goes to standard output; logs go to standard error.
- Declares input and output schemas, and marks its tools as read-only.
- Errors tell the model what to do next: "`Nf6` is not legal: it is White's move."
- Works in any MCP client. Nothing depends on Claude.

## Safety

- The model can never set the engine path or raw engine options. Stockfish's `Debug Log File` option, for example, writes to a file of your choice.
- Paths and resource limits come from the person who starts the server, not from tool calls.
- No network use, except an explicit download of Stockfish checked against a pinned checksum.
- The docs say it is not for games in progress. The server cannot detect that.

## Setup

- Finds Stockfish by a setting, then on the system path, then offers to download it.
- One command to install and one block of client configuration. Linux, macOS and Windows.
- Settings: engine path, threads, memory, highest depth, longest time.

## Version 1 is done when

1. Positions with known answers pass for both colours: mate for and against, stalemate, promotion, en passant, castling, repetition.
2. 100 questions asked in two different orders give identical answers.
3. No bad input crashes the server or reaches the engine: broken FENs, illegal moves, extreme limits, very long input.
4. Cancelling, time limits and an engine crash are tested, and no process is left running.
5. It has been used from at least two MCP clients.
6. Someone who does not know the project can install it from the README alone.

## Open decisions

| Decision | Suggestion | Reason |
|---|---|---|
| Language | Python | The server adds about 10 ms a call in Python, and the search takes far longer, so Go would not feel faster. Python has the most used chess library. Go's advantage is a single file to install |
| Licence | GPL-3.0 | Follows from Python with the `chess` library, which is GPL-3.0. In Go, a permissive licence is possible |
| First release | The four tools of version 1 | Small enough to test well |

Servers like this already exist. The reason for another one is the table of traps above: repeatable answers, no strength settings near the analysis, and results that are hard to misread.
