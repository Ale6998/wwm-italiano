"""Controllore del launcher: tutte le operazioni, senza grafica.

Ogni errore esce come LauncherError, con una frase in italiano e senza tracce tecniche.
"""

import json
import os
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from wwmit.apply import ApplyError, GameState, apply_pack, game_state, keep_reset_target_patched
from wwmit.gamedir import find_game, is_game_dir, resolve_game_dir, search_game, steam_build
from wwmit.install import InstallError, restore
from wwmit.mapfile import FormatError
from wwmit.pack import PackError, read_pack

SETTINGS = "settings.json"
STEAM_URI = "steam://rungameid/3564740"
INSTALLED = "Traduzione installata."
RESET_WATCH_SECONDS = 120.0
RESET_WATCH_INTERVAL = 0.02


@dataclass(frozen=True)
class Report:
    version_text: str
    version_ok: bool | None  # True stessa build, False build diversa, None non verificabile
    patch_text: str
    patch_applied: bool


def _version(pack_build: str | None, game_build: str | None) -> tuple[str, bool | None]:
    if pack_build is None or game_build is None:
        return "Versione non verificabile", None
    if pack_build == game_build:
        return "Versione compatibile", True
    return "Il gioco ha una versione diversa dalla traduzione: i testi nuovi restano in inglese", False


def _patch_text(state: GameState) -> tuple[str, bool]:
    if state == GameState.INSTALLED:
        return "Patch applicata", True
    if state == GameState.NOT_INSTALLED:
        return "Patch non applicata", False
    if state == GameState.UPDATED:
        return "Patch ripristinata dal gioco o gioco aggiornato: riapplica", False
    return "Gioco non trovato", False


class LauncherError(Exception):
    """Errore da mostrare all'utente: una frase in italiano."""


class Launcher:
    def __init__(
        self,
        data: Path,
        pack_path: Path,
        running: Callable[[Path], bool],
        finder: Callable[[], Path | None] = find_game,
        searcher: Callable[[], Path | None] = search_game,
    ) -> None:
        self.data = data
        self.pack_path = pack_path
        self._running = running
        self._finder = finder
        self._searcher = searcher
        self._settings = self._load_settings()

    def _load_settings(self) -> dict:
        """Impostazioni salvate; se il file manca o è rovinato si parte da zero."""
        try:
            value = json.loads((self.data / SETTINGS).read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            return {}
        return value if isinstance(value, dict) else {}

    def _save_settings(self) -> None:
        self.data.mkdir(parents=True, exist_ok=True)
        tmp = self.data / (SETTINGS + ".tmp")
        tmp.write_text(json.dumps(self._settings, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.data / SETTINGS)

    @contextmanager
    def _guarded(self) -> Iterator[None]:
        try:
            yield
        except LauncherError:
            raise
        except FormatError as error:
            raise LauncherError("Un file del gioco non è leggibile: verificare i file con Steam.") from error
        except (InstallError, ApplyError, PackError) as error:
            raise LauncherError(str(error)) from error
        except OSError as error:
            raise LauncherError(
                "Operazione non riuscita: controllare che il gioco sia chiuso e che la cartella sia scrivibile."
            ) from error

    def warning_accepted(self) -> bool:
        return self._settings.get("warning_accepted") is True

    def game(self) -> Path | None:
        chosen = self._settings.get("game")
        if isinstance(chosen, str) and chosen and is_game_dir(Path(chosen)):
            return Path(chosen)
        return self._finder()

    def _require_game(self) -> Path:
        game = self.game()
        if game is None:
            raise LauncherError("Gioco non trovato: scegliere la cartella di Where Winds Meet.")
        return game

    def _require_not_running(self, game: Path) -> None:
        if self._running(game):
            raise LauncherError("Chiudi Where Winds Meet prima di installare o disinstallare.")

    def choose(self, path: Path) -> None:
        game = resolve_game_dir(path)
        if game is None:
            raise LauncherError("In questa cartella non c'è Where Winds Meet: scegliere la cartella giusta.")
        with self._guarded():
            self._settings["game"] = str(game)
            self._save_settings()

    def search(self) -> Path | None:
        """Cerca il gioco con i metodi automatici e poi sul disco; se lo trova lo ricorda."""
        with self._guarded():
            game = self._finder()
            if game is None:
                game = self._searcher()
            if game is None or not is_game_dir(game):
                return None
            self._settings["game"] = str(game)
            self._save_settings()
            return game

    def accept_warning(self) -> None:
        with self._guarded():
            self._settings["warning_accepted"] = True
            self._save_settings()

    def state(self) -> GameState:
        with self._guarded():
            game = self.game()
            if game is None:
                return GameState.NOT_FOUND
            return game_state(game, self.data)

    def pack_date(self) -> str:
        with self._guarded():
            created = read_pack(self.pack_path).created
        try:
            return date.fromisoformat(created).strftime("%d/%m/%Y")
        except ValueError as error:
            raise LauncherError("Il file di traduzione non ha una data valida.") from error

    def report(self) -> Report:
        """Versione e stato della patch, in italiano; non scrive nulla."""
        with self._guarded():
            pack = read_pack(self.pack_path)
        game = self.game()
        if game is None:
            version_text, version_ok = _version(pack.game_build, None)
            return Report(version_text, version_ok, "Gioco non trovato", False)
        with self._guarded():
            state = game_state(game, self.data)
        patch_text, applied = _patch_text(state)
        version_text, version_ok = _version(pack.game_build, steam_build(game))
        return Report(version_text, version_ok, patch_text, applied)

    def launch(self, opener: Callable[[str], None] | None = None) -> None:
        """Avvia il gioco passando da Steam (steam://), non dall'eseguibile del gioco."""
        open_uri = opener if opener is not None else os.startfile
        try:
            pack = read_pack(self.pack_path)
        except (PackError, OSError):
            pack = None
        game = self.game()
        if pack is not None and pack.files and game is not None:
            threading.Thread(
                target=keep_reset_target_patched,
                args=(game, pack),
                kwargs={"timeout": RESET_WATCH_SECONDS, "interval": RESET_WATCH_INTERVAL},
                daemon=True,
            ).start()
        try:
            open_uri(STEAM_URI)
        except OSError as error:
            raise LauncherError("Impossibile avviare Steam.") from error

    def install(self) -> str:
        if not self.warning_accepted():
            raise LauncherError("Prima di installare bisogna accettare l'avviso sul rischio di ban.")
        game = self._require_game()
        self._require_not_running(game)
        with self._guarded():
            apply_pack(game, self.data, read_pack(self.pack_path))
        return INSTALLED

    def uninstall(self) -> str:
        game = self._require_game()
        self._require_not_running(game)
        with self._guarded():
            if game_state(game, self.data) == GameState.NOT_INSTALLED:
                return "La traduzione non è installata: niente da togliere."
            left = restore(game, self.data)
        if left:
            names = ", ".join(Path(rel).name for rel in left)
            return (f"Gioco ripristinato. Lasciati come sono perché non sono né traduzione né originali: {names}.")
        return "Gioco ripristinato: file originali riportati."
