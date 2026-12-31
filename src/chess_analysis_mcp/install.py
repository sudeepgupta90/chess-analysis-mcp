"""Find Stockfish, or download it when the user asks for that."""

import hashlib
import logging
import os
import platform
import shutil
import tarfile
import tempfile
import zipfile
import zlib
from http.client import HTTPException
from pathlib import Path
from urllib.request import Request, urlopen

from mcp.server.mcpserver.exceptions import ToolError

RELEASE = "https://github.com/official-stockfish/Stockfish/releases/download/sf_19/"
MACOS = ("stockfish-macos-universal.tar.gz",  # one file for both Intel and Apple processors
         "a1f0e3bcc5a6927a11fe6fc8e54a779754645f3c2bae2cf13420fd1957adaa77")
# The official builds by system and processor: archive name and published SHA-256.
BUILDS = {
    ("Linux", "x86-64"): ("stockfish-linux-x86-64-universal.tar.gz",
                          "9defc0d4e55d49c65a6d042f3e571a39fcea499ade6dbe741b53b8c65e03611f"),
    ("Linux", "arm64"): ("stockfish-linux-arm64-universal.tar.gz",
                         "fe26cfd1d9db4c8af3d21e24d9ff34cacb31c1f940085a7583da11796f2bac01"),
    ("Linux", "riscv64"): ("stockfish-linux-riscv64-universal.tar.gz",
                           "d4b4d118c003bc669a939d9fb208e3ef6b367730fd79a70dbc278b18475df3d1"),
    ("Darwin", "x86-64"): MACOS,
    ("Darwin", "arm64"): MACOS,
    ("Windows", "x86-64"): ("stockfish-windows-x86-64-universal.zip",
                            "3c8bf1f9ea66a09350a40df4f632288285ac206d99f33ab5842c408fc30b48a7"),
    ("Windows", "arm64"): ("stockfish-windows-arm64-universal.zip",
                           "8372ad3f0d7276deb2c70f801f541ec7db463219fc6d9c7592864e542aa4f401"),
}
# What platform.machine() calls each processor, in lower case.
PROCESSORS = {"x86_64": "x86-64", "amd64": "x86-64", "x64": "x86-64",
              "arm64": "arm64", "aarch64": "arm64", "riscv64": "riscv64"}
TIMEOUT_SECONDS = 30

logger = logging.getLogger(__name__)


class SetupError(ToolError):
    """No usable Stockfish, in words that say what to do. They reach the model, so they name no folder."""


def find_stockfish(configured: Path | None) -> Path:
    """Return the configured program, else the one on the system path, else the downloaded one."""
    if configured is not None:
        if not configured.is_file() or not os.access(configured, os.X_OK):
            logger.error("No program at %s", configured)
            raise SetupError(
                "Stockfish was not found. Ask the user to correct the path that the server is given with --engine."
            )
        return configured.absolute()
    if on_path := _on_path():
        return on_path.absolute()
    downloaded = download_folder() / _program_name()
    if downloaded.is_file():
        return downloaded
    raise SetupError(
        "Stockfish was not found. Ask the user to run `chess-analysis-mcp --install-stockfish`, "
        "or to start the server with --engine and the path of a Stockfish program."
    )


def _on_path() -> Path | None:
    """Return the program on the system path.

    On Windows, shutil.which looks in the current folder first. That can be a project from a stranger, with a
    stockfish.exe of its own. So there only the folders that the path names in full are searched.
    """
    if platform.system() != "Windows":
        found = shutil.which("stockfish")
        return Path(found) if found else None
    for folder in map(Path, os.get_exec_path()):
        program = folder / _program_name()
        if folder.is_absolute() and program.is_file():
            return program
    return None


def download_folder() -> Path:
    """Where this system keeps the data of a user's programs."""
    system = platform.system()
    if system == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif system == "Darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "chess-analysis-mcp"


def _program_name() -> str:
    return "stockfish.exe" if platform.system() == "Windows" else "stockfish"


def install_stockfish() -> Path:
    """Download the official build for this computer, if its checksum is the published one."""
    name, checksum = _build()
    member = "stockfish/" + name.removesuffix(".tar.gz").removesuffix(".zip")
    if name.endswith(".zip"):
        member += ".exe"
    target = download_folder() / _program_name()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        # Work in a throwaway folder, so that an interrupted download never looks installed.
        with tempfile.TemporaryDirectory(dir=target.parent) as work:
            archive = Path(work) / name
            request = Request(RELEASE + name, headers={"User-Agent": "chess-analysis-mcp"})
            with urlopen(request, timeout=TIMEOUT_SECONDS) as response, archive.open("wb") as file:
                shutil.copyfileobj(response, file)
            with archive.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != checksum:
                    raise SetupError("The downloaded Stockfish has the wrong checksum, so it was not installed.")
            program = Path(work) / target.name
            program.write_bytes(_read_member(archive, member))
            program.chmod(0o755)
            os.replace(program, target)
    except (OSError, HTTPException) as error:
        raise SetupError(f"Stockfish could not be installed: {error}") from error
    return target


def _build() -> tuple[str, str]:
    """Return the archive name and checksum of the official build for this computer."""
    system, machine = platform.system(), platform.machine()
    build = BUILDS.get((system, PROCESSORS.get(machine.lower())))
    if build is None:
        raise SetupError(
            f"There is no Stockfish download for this computer ({system}, {machine}). Install Stockfish by hand from "
            "https://stockfishchess.org/download/ and start the server with --engine and its path."
        )
    return build


def _read_member(archive: Path, member: str) -> bytes:
    """Read one file from the archive. The paths inside are never used to write."""
    missing = f"The Stockfish archive has no file {member}, so it was not installed."
    try:
        if archive.suffix == ".zip":
            with zipfile.ZipFile(archive) as zipped:
                return zipped.read(member)
        with tarfile.open(archive) as tar:
            info = tar.getmember(member)
            if not info.isfile():
                raise SetupError(missing)
            return tar.extractfile(info).read()
    except KeyError as error:
        raise SetupError(missing) from error
    # RuntimeError: zipfile, for a member that is encrypted or compressed in an unknown way.
    except (tarfile.TarError, zipfile.BadZipFile, zlib.error, EOFError, RuntimeError) as error:
        raise SetupError(f"The Stockfish archive is damaged, so it was not installed: {error}") from error
