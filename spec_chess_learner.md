# What gambit-ai needs from this server

Status: draft for review. Nothing is built yet.

[gambit-ai](https://github.com/sudeepgupta90/gambit-ai) (working folder `chess-learner`) is an open-source chess coach for players rated about 800 to 1800. It analyses a player's own games with Stockfish, names the mistakes that keep coming back, and writes a report. Next, a language model will explain those findings.

This file lists only what gambit-ai needs. General behaviour is in [spec_stockfish_mcp.md](spec_stockfish_mcp.md). **Nothing here may make the server depend on gambit-ai.**

## Who does what

| Part | Job |
|---|---|
| gambit-ai | Knows the player's games. Decides what was a mistake, its cause and its theme. Writes a fact sheet for a move |
| This server | Answers new questions about any position: "what if I had played this?" |
| The model | Explains both in words that suit the player. Judges nothing itself |

If the two disagree about a move from a game, the fact sheet wins, because the player's report is built on it. The model should mention the difference.

gambit-ai keeps analysing whole games by itself. That is tens of thousands of positions, and sending them through MCP would only add work.

## What a player will ask

| Question | Tool |
|---|---|
| "Why is Qxf2 better than my Ke5?" | `compare_moves` |
| "What if they answer with the rook?" | `play_moves`, then `analyse` |
| "Was that move findable for me?" | `how_hard` |
| "Does this line really win a piece?" | `play_moves`, then `analyse` at the end of the line |

## Requirements

1. **`how_hard` belongs in the first version used by gambit-ai**, although the generic plan has it in version 2.
2. **Depth can be set per request**, including low depths from 1 upwards.
3. **Clean memory for every question.** Otherwise an earlier deep search makes a hard move look easy.
4. **No Elo or skill setting anywhere near the analysis.** The player's rating is never sent to the server. It only tells the model which findings to stress and how to word them.
5. **Raw `centipawns` and `mate_in` in every answer**, so that gambit-ai can apply its own win-chance formula: `100 / (1 + exp(-0.00368208 * centipawns))`, with centipawns limited to ±1000.
6. **Exact lines in both notations**, so that every move the model mentions can be checked.
7. **No usernames, links or ratings in any request.** Positions and moves are enough.
8. **The same Stockfish.** The server can be pointed at the engine gambit-ai already installed, and reports its version.

## How `how_hard` should work

Search the position once from depth 1 to 12 with one thread and a clean memory. Return the first depth from which the given move stays the best move until the end, or "not settled".

Why it is worth having: in 865 positions with one clearly best move, players rated about 660 to 1020 found the move this often:

| Stockfish settles on it at depth | Found by the players |
|---|---|
| 1 | 67% |
| 2 to 8 | about 40% |
| 9 or more | 24% of only 25 positions |

- Depths 10, 16, 20 and 25 do not separate easy from hard: by depth 10, Stockfish already had 847 of the 865 moves.
- It only means something if one move is clearly best. If the second-best move is within 10 points of win chance, answer "not rated".
- It rates the move, not the player. Shallow Stockfish does not play like a person of a given rating.
- The server returns the depth. Words such as "hard for you" are gambit-ai's or the model's business.
- Not yet known: the right bands for players above 1020.

## Accepted when

1. For 100 positions from real games, `how_hard` gives the same depth as gambit-ai's own measurement with the same engine.
2. `analyse` and gambit-ai agree on the best move when engine version, depth, threads, number of lines and clean memory are the same.
3. In ten real coaching chats, no move or score that came from the server is wrong.
4. gambit-ai still works fully without the server.

## Open question

Should gambit-ai and the server share engine code, as one Python package? It avoids doing the same work twice but ties their releases together. Suggestion: start separate, compare results with the first two checks above, and decide after version 1.
