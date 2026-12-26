"""Finestra del launcher: solo disegno e chiamate a Launcher.

Le operazioni lunghe girano in un thread che non tocca Tkinter; i risultati tornano al thread
principale con una coda letta a intervalli. Chiudere durante un'operazione aspetta che finisca.
"""

import ctypes
import os
import queue
import sys
import threading
import tkinter as tk
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

from wwmit.gamedir import game_running
from wwmit.launcher import Launcher, LauncherError, Report
from wwmit.theme import (
    BACKGROUND,
    CARD,
    CARD_BORDER,
    FONT_SMALL,
    FONT_SUBTITLE,
    FONT_TITLE,
    GOLD,
    MUTED,
    NEUTRAL,
    OK,
    TEXT,
    WARNING,
    FlatButton,
    StatusDot,
    card,
    label,
    px,
)

TITLE = "Where Winds Meet — Italiano"
NOT_FOUND_HINT = "Gioco non trovato: premi Cambia e scegli la cartella del gioco (va bene anche la cartella di Steam)."
SEARCHING = "Ricerca della cartella del gioco in corso..."
SEARCH_FAILED = "Gioco non trovato durante la ricerca: usare Cambia e scegliere la cartella a mano."
PACK_NAME = "traduzione-it.wwmit"
WARNING_TEXT = (
    "Modificare i file di Where Winds Meet può violare le regole del gioco e portare al ban dell'account. "
    "Continuare a tuo rischio?"
)
ASK_APPLY_BEFORE_LAUNCH = "Patch non applicata. Applicarla prima di avviare?"
LAUNCHED = "Avvio del gioco richiesto a Steam."
UNEXPECTED = "Errore imprevisto: l'operazione non è stata completata."
ALREADY_RUNNING = "Il launcher è già aperto: cercarlo tra le finestre aperte."
MUTEX_NAME = "Local\\WWM-Italiano-launcher"
ERROR_ALREADY_EXISTS = 183
POLL_MS = 100

# Misure in pixel di progetto (a 96 DPI): px() le converte in pixel reali.
WINDOW_WIDTH = 520
PADDING = 24
GAP = 8
CONTENT_WIDTH = WINDOW_WIDTH - 2 * PADDING
CARD_PADDING = 16
CARD_INNER_WIDTH = CONTENT_WIDTH - 2 - 2 * CARD_PADDING  # 2 px di bordo
DOT_SIZE = 10
NAME_WIDTH = 84
TEXT_WRAP = CARD_INNER_WIDTH - DOT_SIZE - 2 * GAP - NAME_WIDTH


def dot_color(ok: bool | None) -> str:
    """Colore del pallino di uno stato: verde se ok, ambra se no, neutro se non si sa."""
    if ok is None:
        return NEUTRAL
    return OK if ok else WARNING


class LauncherWindow:
    def __init__(self, root: tk.Tk, launcher: Launcher) -> None:
        self.root = root
        self.launcher = launcher
        self.results: queue.Queue[tuple[Callable[[Any], None] | None, Any]] = queue.Queue()
        self.busy = False
        self.closing = False
        self.game_found = False
        self.patch_applied = False
        self.game_text = tk.StringVar(master=root, value="…")
        self.version_text = tk.StringVar(master=root, value="…")
        self.patch_text = tk.StringVar(master=root, value="…")
        self.message_text = tk.StringVar(master=root, value="")
        root.title(TITLE)
        root.configure(bg=BACKGROUND)
        root.resizable(False, False)
        self._build()
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._start(self._read_view, self._show)
        root.after(POLL_MS, self._poll)

    def _build(self) -> None:
        outer = tk.Frame(self.root, bg=BACKGROUND, padx=px(self.root, PADDING), pady=px(self.root, PADDING))
        outer.pack(fill="both", expand=True)
        outer.grid_columnconfigure(0, minsize=px(self.root, CONTENT_WIDTH), weight=1)
        self._build_header(outer)
        self._build_card(outer)
        self._build_actions(outer)
        label(
            outer,
            textvariable=self.message_text,
            surface=BACKGROUND,
            fg=MUTED,
            wraplength=px(self.root, CONTENT_WIDTH),
            justify="left",
            anchor="w",
        ).grid(row=6, column=0, sticky="ew", pady=(px(self.root, 2 * GAP), 0))
        self._buttons = [
            self.launch_button, self.install_button, self.uninstall_button, self.check_button,
            self.search_button, self.change_button,
        ]

    def _build_header(self, outer: tk.Frame) -> None:
        label(outer, text="Where Winds Meet", surface=BACKGROUND, fg=GOLD, font=FONT_TITLE, anchor="w").grid(
            row=0, column=0, sticky="ew"
        )
        label(outer, text="Traduzione italiana", surface=BACKGROUND, fg=MUTED, font=FONT_SUBTITLE, anchor="w").grid(
            row=1, column=0, sticky="ew"
        )
        tk.Frame(outer, height=1, bg=GOLD).grid(
            row=2, column=0, sticky="ew", pady=(px(self.root, GAP), px(self.root, 2 * GAP))
        )

    def _build_card(self, outer: tk.Frame) -> None:
        frame = card(outer)
        frame.grid(row=3, column=0, sticky="ew")
        inner = tk.Frame(frame, bg=CARD, padx=px(self.root, CARD_PADDING), pady=px(self.root, CARD_PADDING))
        inner.pack(fill="both", expand=True)
        inner.grid_columnconfigure(1, minsize=px(self.root, NAME_WIDTH))
        inner.grid_columnconfigure(2, weight=1)
        self.patch_dot = StatusDot(inner, surface=CARD, size=px(self.root, DOT_SIZE))
        self.version_dot = StatusDot(inner, surface=CARD, size=px(self.root, DOT_SIZE))
        self._status_row(inner, 0, "Patch", self.patch_dot, self.patch_text, px(self.root, GAP))
        self._status_row(inner, 1, "Versione", self.version_dot, self.version_text, 0)
        tk.Frame(inner, height=1, bg=CARD_BORDER).grid(
            row=2, column=0, columnspan=3, sticky="ew", pady=(px(self.root, 2 * GAP), px(self.root, 2 * GAP))
        )
        label(inner, text="Cartella del gioco", surface=CARD, fg=MUTED, font=FONT_SMALL, anchor="w").grid(
            row=3, column=0, columnspan=2, sticky="ew"
        )
        buttons = tk.Frame(inner, bg=CARD)
        buttons.grid(row=3, column=2, sticky="e")
        self.search_button = FlatButton(
            buttons, "Cerca nel PC", self._on_search, surface=CARD, padx=px(self.root, 14), pady=px(self.root, 4)
        )
        self.search_button.pack(side="left", padx=(0, px(self.root, GAP)))
        self.change_button = FlatButton(
            buttons, "Cambia", self._on_change, surface=CARD, padx=px(self.root, 14), pady=px(self.root, 4)
        )
        self.change_button.pack(side="left")
        label(
            inner,
            textvariable=self.game_text,
            surface=CARD,
            fg=TEXT,
            wraplength=px(self.root, CARD_INNER_WIDTH),
            justify="left",
            anchor="w",
        ).grid(row=4, column=0, columnspan=3, sticky="ew", pady=(px(self.root, GAP), 0))

    def _status_row(
        self, inner: tk.Frame, row: int, name: str, dot: StatusDot, text: tk.StringVar, below: int
    ) -> None:
        dot.grid(row=row, column=0, sticky="n", padx=(0, px(self.root, GAP)), pady=(px(self.root, 4), below))
        label(inner, text=name, surface=CARD, fg=MUTED, anchor="w").grid(
            row=row, column=1, sticky="nw", padx=(0, px(self.root, GAP)), pady=(0, below)
        )
        label(
            inner,
            textvariable=text,
            surface=CARD,
            wraplength=px(self.root, TEXT_WRAP),
            justify="left",
            anchor="w",
        ).grid(row=row, column=2, sticky="nw", pady=(0, below))

    def _build_actions(self, outer: tk.Frame) -> None:
        root = self.root
        self.launch_button = FlatButton(
            outer, "Avvia gioco", self._on_launch, primary=True, padx=px(root, 16), pady=px(root, 12)
        )
        self.launch_button.grid(row=4, column=0, sticky="ew", pady=(px(root, 2 * GAP), 0))
        row = tk.Frame(outer, bg=BACKGROUND)
        row.grid(row=5, column=0, sticky="ew", pady=(px(root, GAP), 0))
        half = px(root, GAP / 2)
        pad_x, pad_y = px(root, 12), px(root, 10)
        self.install_button = FlatButton(row, "Applica patch", self._on_install, padx=pad_x, pady=pad_y)
        self.uninstall_button = FlatButton(row, "Disinstalla", self._on_uninstall, padx=pad_x, pady=pad_y)
        self.check_button = FlatButton(row, "Controlla", self._on_check, padx=pad_x, pady=pad_y)
        for column, button in enumerate((self.install_button, self.uninstall_button, self.check_button)):
            row.grid_columnconfigure(column, weight=1, uniform="azioni")
            button.grid(
                row=0,
                column=column,
                sticky="ew",
                padx=(0 if column == 0 else half, 0 if column == 2 else half),
            )

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        for button in self._buttons:
            button.set_enabled(not busy)

    def _start(self, work: Callable[[], Any], on_done: Callable[[Any], None]) -> None:
        """Esegue `work` in un thread; il risultato va a `on_done` nel thread principale."""
        self._set_busy(True)

        def target() -> None:
            try:
                self.results.put((on_done, work()))
            except LauncherError as error:
                self.results.put((None, str(error)))
            except Exception:
                self.results.put((None, UNEXPECTED))

        threading.Thread(target=target, daemon=True).start()

    def _poll(self) -> None:
        try:
            callback, payload = self.results.get_nowait()
        except queue.Empty:
            self.root.after(POLL_MS, self._poll)
            return
        self._set_busy(False)
        if callback is None:
            self.message_text.set(payload)
        else:
            callback(payload)
        if self.closing and not self.busy:
            self.root.destroy()
            return
        self.root.after(POLL_MS, self._poll)

    def _read_view(self) -> tuple[Path | None, Report]:
        return self.launcher.game(), self.launcher.report()

    def _show(self, view: tuple[Path | None, Report]) -> None:
        game, report = view
        self.game_text.set(str(game) if game else "non trovato")
        self.version_text.set(report.version_text)
        self.patch_text.set(report.patch_text)
        self.version_dot.set_color(dot_color(report.version_ok))
        self.patch_dot.set_color(dot_color(report.patch_applied if game is not None else None))
        self.game_found = game is not None
        self.patch_applied = report.patch_applied
        current = self.message_text.get()
        if game is None and current in ("", NOT_FOUND_HINT):
            self.message_text.set(NOT_FOUND_HINT)
        elif game is not None and current == NOT_FOUND_HINT:
            self.message_text.set("")

    def _after_action(self, message: str) -> None:
        self.message_text.set(message)
        self._start(self._read_view, self._show)

    def _warning_ok(self) -> bool:
        """Avviso sul rischio ban: chiesto una sola volta, prima della prima installazione."""
        if self.launcher.warning_accepted():
            return True
        if not messagebox.askokcancel("Avviso", WARNING_TEXT, parent=self.root):
            return False
        try:
            self.launcher.accept_warning()
        except LauncherError as error:
            self.message_text.set(str(error))
            return False
        return True

    def _launch(self) -> str:
        self.launcher.launch()
        return LAUNCHED

    def _install_and_launch(self) -> str:
        message = self.launcher.install()
        self.launcher.launch()
        return f"{message} {LAUNCHED}"

    def _on_install(self) -> None:
        if self._warning_ok():
            self._start(self.launcher.install, self._after_action)

    def _on_launch(self) -> None:
        if not self.game_found or self.patch_applied:
            self._start(self._launch, self._after_action)
            return
        answer = messagebox.askyesnocancel("Avvia gioco", ASK_APPLY_BEFORE_LAUNCH, parent=self.root)
        if answer is None:
            return
        if answer is False:
            self._start(self._launch, self._after_action)
            return
        if self._warning_ok():
            self._start(self._install_and_launch, self._after_action)

    def _on_uninstall(self) -> None:
        self._start(self.launcher.uninstall, self._after_action)

    def _on_check(self) -> None:
        self._start(self._read_view, self._show)

    def _on_change(self) -> None:
        path = filedialog.askdirectory(parent=self.root, title="Cartella di Where Winds Meet")
        if not path:
            return
        try:
            self.launcher.choose(Path(path))
        except LauncherError as error:
            self.game_text.set(str(Path(path)))
            self.message_text.set(str(error))
            return
        self.message_text.set("")
        self._start(self._read_view, self._show)

    def _on_search(self) -> None:
        self.message_text.set(SEARCHING)
        self._start(self.launcher.search, self._after_search)

    def _after_search(self, found: Path | None) -> None:
        if found is None:
            self.message_text.set(SEARCH_FAILED)
            return
        self.message_text.set("")
        self._start(self._read_view, self._show)

    def _on_close(self) -> None:
        if self.busy:
            self.closing = True
            self.message_text.set("Attendere: l'operazione in corso sta per finire.")
        else:
            self.root.destroy()


def _pack_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent / PACK_NAME
    return Path(__file__).resolve().parent.parent / "work" / PACK_NAME


def _enable_dpi_awareness() -> None:
    """Senza questo Windows sfoca la finestra sugli schermi con scala diversa dal 100%.

    Sui sistemi che non lo supportano la chiamata non esiste o fallisce: la finestra resta com'è.
    """
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def icon_path() -> Path:
    """Icona della finestra: dentro l'exe sta nella cartella di estrazione, altrimenti nel progetto."""
    base = getattr(sys, "_MEIPASS", None)
    return (Path(base) if base else Path(__file__).resolve().parent.parent) / "assets" / "icon.ico"


def _set_icon(root: tk.Tk) -> None:
    """Se l'icona manca resta quella di Tk: non è un motivo per non aprire il launcher."""
    try:
        root.iconbitmap(default=str(icon_path()))
    except tk.TclError:
        pass


def claim_single_instance(name: str = MUTEX_NAME) -> bool:
    """Vero se questa è la prima copia del launcher, con un mutex di Windows dal nome dato.

    Il mutex resta aperto finché il programma vive. Fuori da Windows, o se il mutex non si può creare, si parte comunque.
    """
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE
        handle = kernel32.CreateMutexW(None, False, name)
    except (AttributeError, OSError):
        return True
    if not handle:
        return True
    return ctypes.get_last_error() != ERROR_ALREADY_EXISTS


def main() -> None:
    _enable_dpi_awareness()
    root = tk.Tk()
    _set_icon(root)
    if not claim_single_instance():
        root.withdraw()
        messagebox.showinfo(TITLE, ALREADY_RUNNING, parent=root)
        root.destroy()
        return
    data = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "WWM-Italiano"
    LauncherWindow(root, Launcher(data, _pack_path(), game_running))
    root.mainloop()
