"""A UCI engine that plays no chess. It writes down what it is told, and misbehaves on request."""

import os
import sys
import time

log, mode = sys.argv[1:]


def say(*lines):
    print(*lines, sep="\n", flush=True)


def note(text):
    with open(log, "a") as file:
        file.write(text + "\n")


note(f"pid {os.getpid()}")
searching, lines = False, "1"
for line in sys.stdin:
    command = line.strip()
    note(command)
    if command == "uci":
        if mode == "silent":
            time.sleep(60)
        if mode == "slow start":
            time.sleep(0.3)
        say("id name Stockfish Fake", "option name Threads type spin default 1 min 1 max 8")
        say("option name Hash type spin default 16 min 1 max 1024")
        say("option name MultiPV type spin default 1 min 1 max 9", "uciok")
    elif command.startswith("setoption name MultiPV"):
        lines = command.split()[-1]
    elif command == "isready":
        say("readyok")
    elif command.startswith("go"):
        searching = True
        say("info depth 1 multipv 1 score cp 11 pv e2e4 e7e5", "info depth 2 multipv 1 score cp 22 pv d2d4 d7d5")
        if mode == "crash":
            os._exit(3)
        if mode == "stuck":  # not even the end of its input ends it
            time.sleep(60)
        if mode in ("endless", "deaf"):
            # What Stockfish may report of a depth it has not finished.
            say("info depth 3 multipv 1 score cp 900 lowerbound pv a2a4")
            continue
        searching = False
        if mode == "undecided" and lines == "2":  # looking for two moves can end with another best move
            say("info depth 3 multipv 1 score cp 400 pv d2d4 d7d5", "info depth 3 multipv 2 score cp 0 pv c2c4 c7c5")
            say("bestmove d2d4")
            continue
        say("info depth 3 multipv 1 score cp 33 pv c2c4 c7c5")
        say("info depth 3 multipv 1 score cp -900 upperbound pv a2a4")
        say("bestmove c2c4")
    elif command == "stop" and mode == "endless" and searching:
        searching = False
        say("info depth 3 multipv 1 score cp 700 pv a2a4 a7a5", "bestmove a2a4")
    elif command == "quit":
        break
