"""Trovare la cartella del gioco tra le librerie di Steam, e capire se il gioco è aperto.

Registro e file di Steam sono dati esterni: se mancano o sono rovinati si va avanti senza, mai con un'eccezione.
"""

import os
import re
import sys
from collections import deque
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

from wwmit.install import TARGETS

APP_ID = "3564740"
GAME_FOLDER = "Where Winds Meet"  # cartella predefinita, se il manifest non dice altro
_MANIFEST = f"appmanifest_{APP_ID}.acf"
_VALUE = r'"((?:[^"\\]|\\.)*)"'
_PATH_KEY = re.compile(rf'"path"\s+{_VALUE}')
_OLD_PATH = re.compile(rf'^\s*"\d+"\s+{_VALUE}\s*$', re.MULTILINE)  # formato vecchio: "1" "D:\\Giochi"
_INSTALLDIR = re.compile(rf'"installdir"\s+{_VALUE}')
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
MAX_PROCESSES = 8192


def is_game_dir(path: Path) -> bool:
    """Vero se la cartella esiste e contiene almeno uno dei file di traduzione."""
    try:
        return path.is_dir() and any((path / rel).is_file() for rel in TARGETS)
    except (OSError, ValueError):
        return False


MAX_PARENT_LEVELS = 8
MAX_SEARCH_DEPTH = 8
_SKIP_DIRS = frozenset({
    "Windows", "$Recycle.Bin", "System Volume Information", "Recovery", "PerfLogs", "Config.Msi",
    "$WinREAgent", "MSOCache", "AppData", "WindowsApps", "node_modules", "__pycache__", ".git",
    ".venv", "venv",
})
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _local_roots() -> list[Path]:
    """Unità locali e rimovibili (niente rete né CD); su Windows, altrimenti la radice."""
    if sys.platform == "win32":
        try:
            import ctypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            mask = kernel32.GetLogicalDrives()
            roots = []
            for index in range(26):
                if mask & (1 << index):
                    root = f"{chr(65 + index)}:\\"
                    if kernel32.GetDriveTypeW(root) in (2, 3):  # DRIVE_REMOVABLE, DRIVE_FIXED
                        roots.append(Path(root))
            return roots
        except (AttributeError, OSError):
            pass
    return [Path("/")]


def _is_real_dir(entry: os.DirEntry) -> bool:
    if entry.is_symlink() or not entry.is_dir(follow_symlinks=False):
        return False
    try:
        attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)
    except OSError:
        return False
    return not (attributes & _FILE_ATTRIBUTE_REPARSE_POINT)


def search_game(roots: Iterable[Path] | None = None, max_depth: int = MAX_SEARCH_DEPTH) -> Path | None:
    """Cerca la cartella di Where Winds Meet nelle unità indicate, in ampiezza.

    Salta cartelle di sistema, link/giunzioni e cartelle illeggibili; restituisce la prima trovata.
    """
    queue: deque[tuple[Path, int]] = deque()
    for root in (roots if roots is not None else _local_roots()):
        queue.append((Path(root), 0))
    seen: set[str] = set()
    while queue:
        folder, depth = queue.popleft()
        try:
            key = os.path.normcase(os.path.abspath(folder))
        except OSError:
            continue
        if key in seen:
            continue
        seen.add(key)
        if is_game_dir(folder):
            return folder
        if depth >= max_depth:
            continue
        try:
            entries = list(os.scandir(folder))
        except (OSError, ValueError):
            continue
        for entry in entries:
            if entry.name in _SKIP_DIRS or entry.name.startswith("$"):
                continue
            if not _is_real_dir(entry):
                continue
            child = Path(entry.path)
            if is_game_dir(child):
                return child
            if depth + 1 < max_depth:
                queue.append((child, depth + 1))
    return None


def _child_folders(folder: Path) -> list[Path]:
    try:
        return sorted(child for child in folder.iterdir() if child.is_dir())
    except (OSError, ValueError):
        return []


def resolve_game_dir(path: Path) -> Path | None:
    """Cartella del gioco a partire dalla scelta dell'utente, o None.

    Nell'ordine: la scelta stessa, i suoi genitori (fino a MAX_PARENT_LEVELS), le cartelle figlie di `path`,
    di `path/common` e di `path/steamapps/common` (così va bene anche la libreria Steam, anche con il gioco rinominato).
    Nessuna scansione più profonda; le cartelle illeggibili si saltano.
    """
    candidates = [path, *list(path.parents)[:MAX_PARENT_LEVELS]]
    candidates += _child_folders(path) + _child_folders(path / "common") + _child_folders(path / "steamapps" / "common")
    for candidate in candidates:
        if is_game_dir(candidate):
            return candidate
    return None


def _unescape(value: str) -> str:
    return re.sub(r"\\(.)", r"\1", value)


_BUILDID = re.compile(r'"buildid"\s+"(\d+)"')


def steam_build(game: Path) -> str | None:
    """Buildid Steam del gioco, dal manifest nella cartella steamapps sopra `game`; None se manca o non si legge."""
    text = _read_text(game.parent.parent / _MANIFEST)
    match = _BUILDID.search(text) if text else None
    return match.group(1) if match else None


def _steam_root_from_registry() -> Path | None:
    try:
        import winreg
    except ImportError:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            value, _kind = winreg.QueryValueEx(key, "SteamPath")
    except OSError:
        return None
    return Path(value) if isinstance(value, str) and value else None


def _read_text(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _libraries(steam_root: Path) -> list[Path]:
    """La libreria predefinita più quelle elencate in libraryfolders.vdf (senza duplicati)."""
    found = [steam_root]
    text = _read_text(steam_root / "steamapps" / "libraryfolders.vdf") or ""
    values = [_unescape(match.group(1)) for match in _PATH_KEY.finditer(text)]
    values += [_unescape(match.group(1)) for match in _OLD_PATH.finditer(text)]
    for value in values:
        if ":" in value or "\\" in value or "/" in value:  # le voci "apps" hanno numeri, non percorsi
            library = Path(value)
            if library not in found:
                found.append(library)
    return found


def _installdir(library: Path) -> str:
    """Cartella sotto steamapps/common dal manifest del gioco, altrimenti quella predefinita."""
    text = _read_text(library / "steamapps" / _MANIFEST) or ""
    match = _INSTALLDIR.search(text)
    name = _unescape(match.group(1)).strip() if match else ""
    if not name or any(sep in name for sep in ("/", "\\")) or name in (".", ".."):
        return GAME_FOLDER
    return name


def find_game(steam_root: Path | None = None) -> Path | None:
    """Cartella del gioco nelle librerie di Steam, o None. Il registro si legge solo senza `steam_root`."""
    if steam_root is None:
        steam_root = _steam_root_from_registry()
        if steam_root is None:
            return None
    for library in _libraries(steam_root):
        candidate = library / "steamapps" / "common" / _installdir(library)
        if is_game_dir(candidate):
            return candidate
    return None


def _process_images() -> Iterator[str]:
    """Percorso dell'eseguibile di ogni processo che si può interrogare (su Windows, con ctypes)."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    psapi = ctypes.WinDLL("psapi")
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD),
    ]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    psapi.EnumProcesses.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    psapi.EnumProcesses.restype = wintypes.BOOL

    pids = (wintypes.DWORD * MAX_PROCESSES)()
    needed = wintypes.DWORD()
    if not psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(needed)):
        return
    for pid in pids[: needed.value // ctypes.sizeof(wintypes.DWORD)]:
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            continue  # processo che non si può interrogare: si salta
        try:
            buffer = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(32768)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                yield buffer.value
        finally:
            kernel32.CloseHandle(handle)


def _canonical(path: str | Path) -> str:
    """Percorso reale (collegamenti e giunzioni risolti), senza distinguere maiuscole su Windows."""
    return os.path.normcase(os.path.realpath(path))


def game_running(game: Path, process_paths: Callable[[], Iterable[str]] = _process_images) -> bool:
    """Vero se un processo ha l'eseguibile dentro la cartella del gioco (senza distinguere maiuscole)."""
    folder = _canonical(game).rstrip(os.sep) + os.sep
    return any(_canonical(image).startswith(folder) for image in process_paths())
