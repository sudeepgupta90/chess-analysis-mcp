import os
import sys
import time
from pathlib import Path

import pytest

FAKE = Path(__file__).with_name("fake_engine.py")


class FakeEngine:
    def __init__(self, folder, mode):
        self.path = folder / f"stockfish-{mode}"
        self.log = folder / f"{mode}.log"
        self.path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "{self.log}" "{mode}"\n')
        self.path.chmod(0o755)

    @property
    def commands(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    @property
    def pids(self):
        return [int(line.split()[1]) for line in self.commands if line.startswith("pid ")]


@pytest.fixture
def fake(tmp_path):
    return lambda mode="normal": FakeEngine(tmp_path, mode)


@pytest.fixture
def stockfish():
    path = os.environ.get("STOCKFISH")
    if not path:
        pytest.skip("set STOCKFISH to the path of a Stockfish program")
    return Path(path)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def wait_until(condition, seconds=5):
    """Wait for something that another process does."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.02)
    return False
