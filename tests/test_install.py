import hashlib
import io
import os
import platform
import tarfile
import zipfile
from urllib.error import URLError

import pytest

from chess_analysis_mcp import install
from chess_analysis_mcp.install import SetupError, download_folder, find_stockfish, install_stockfish

BINARY = b"#!/bin/sh\necho fake engine\n"
PROGRAM = "stockfish/stockfish-linux-x86-64-universal"


def tar(name=PROGRAM, kind=tarfile.REGTYPE):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        member = tarfile.TarInfo(name)
        member.type = kind
        member.linkname = "/etc/passwd" if kind == tarfile.SYMTYPE else ""
        member.size = len(BINARY) if kind == tarfile.REGTYPE else 0
        archive.addfile(member, io.BytesIO(BINARY))
    return buffer.getvalue()


def serve(monkeypatch, data, checksum=None):
    """Pretend that `data` is the official build for this computer. Returns the addresses asked for."""
    asked = []

    def opener(request, timeout):
        asked.append(request.full_url)
        return io.BytesIO(data)

    monkeypatch.setattr(install, "urlopen", opener)
    name, _ = install._build()
    key = (platform.system(), install.PROCESSORS[platform.machine().lower()])
    monkeypatch.setitem(install.BUILDS, key, (name, checksum or hashlib.sha256(data).hexdigest()))
    return asked


@pytest.fixture(autouse=True)
def computer(monkeypatch, tmp_path):
    """A Linux computer with nothing installed, whose network cannot be reached."""
    monkeypatch.setattr(platform, "system", lambda: "Linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))

    def no_network(*args, **kwargs):
        raise AssertionError("a test tried to use the network")

    monkeypatch.setattr(install, "urlopen", no_network)


def program(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(BINARY)
    path.chmod(0o755)
    return path


def test_looks_at_the_setting_then_the_path_then_the_download(tmp_path):
    with pytest.raises(SetupError, match="chess-analysis-mcp --install-stockfish"):
        find_stockfish(None)
    downloaded = program(download_folder() / "stockfish")
    assert find_stockfish(None) == downloaded
    on_path = program(tmp_path / "bin" / "stockfish")
    assert find_stockfish(None) == on_path
    configured = program(tmp_path / "elsewhere" / "engine")
    assert find_stockfish(configured) == configured


def test_on_windows_the_current_folder_is_not_searched(monkeypatch, tmp_path):
    monkeypatch.setattr(platform, "system", lambda: "Windows")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    monkeypatch.setenv("PATH", os.pathsep.join(["", ".", str(tmp_path / "bin")]))
    program(tmp_path / "project" / "stockfish.exe")
    monkeypatch.chdir(tmp_path / "project")
    with pytest.raises(SetupError, match="was not found"):
        find_stockfish(None)
    on_path = program(tmp_path / "bin" / "stockfish.exe")
    assert find_stockfish(None) == on_path


@pytest.mark.parametrize("exists", [False, True])
def test_a_wrong_setting_is_an_error_that_does_not_reveal_the_path(tmp_path, exists):
    program(tmp_path / "bin" / "stockfish")
    configured = tmp_path / "secret" / "stockfish"
    if exists:
        program(configured).chmod(0o644)
    with pytest.raises(SetupError, match="--engine") as error:
        find_stockfish(configured)
    assert "secret" not in str(error.value)


def test_downloads_the_official_build(monkeypatch):
    asked = serve(monkeypatch, tar())
    path = install_stockfish()
    assert asked == [
        "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/"
        "stockfish-linux-x86-64-universal.tar.gz"
    ]
    assert path == download_folder() / "stockfish" == find_stockfish(None)
    assert path.read_bytes() == BINARY
    assert path.stat().st_mode & 0o111
    assert [file.name for file in download_folder().iterdir()] == ["stockfish"]


def test_downloads_a_zip_on_windows(monkeypatch, tmp_path):
    monkeypatch.setattr(platform, "system", lambda: "Windows")
    monkeypatch.setattr(platform, "machine", lambda: "AMD64")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("stockfish/stockfish-windows-x86-64-universal.exe", BINARY)
    serve(monkeypatch, buffer.getvalue())
    path = install_stockfish()
    assert path == tmp_path / "local" / "chess-analysis-mcp" / "stockfish.exe"
    assert path.read_bytes() == BINARY


@pytest.mark.parametrize(
    "data, checksum, reason",
    [
        (tar(), "0" * 64, "wrong checksum"),
        (tar("stockfish/other"), None, "no file"),
        (tar(kind=tarfile.SYMTYPE), None, "no file"),
        (b"not an archive", None, "damaged"),
        (tar()[:60], None, "damaged"),
    ],
)
def test_a_bad_download_installs_nothing(monkeypatch, data, checksum, reason):
    serve(monkeypatch, data, checksum)
    with pytest.raises(SetupError, match=reason):
        install_stockfish()
    assert list(download_folder().iterdir()) == []


def test_a_failed_download_says_so(monkeypatch):
    def broken(request, timeout):
        raise URLError("no route")

    monkeypatch.setattr(install, "urlopen", broken)
    with pytest.raises(SetupError, match="no route"):
        install_stockfish()


def test_an_unknown_computer_is_told_to_install_it_by_hand(monkeypatch):
    monkeypatch.setattr(platform, "machine", lambda: "sparc")
    with pytest.raises(SetupError, match="sparc.*stockfishchess.org"):
        install_stockfish()


@pytest.mark.parametrize("system", ["Linux", "Darwin", "Windows"])
@pytest.mark.parametrize("machine", ["x86_64", "arm64"])
def test_the_common_computers_have_a_build(monkeypatch, system, machine):
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)
    name, checksum = install._build()
    assert system.lower().replace("darwin", "macos") in name
    assert len(checksum) == 64
