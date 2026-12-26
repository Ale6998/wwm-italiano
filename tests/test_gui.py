import sys
import time
import tkinter as tk
import unittest
import uuid
from pathlib import Path
from unittest import mock

from wwmit import gui
from wwmit.gui import NOT_FOUND_HINT, LauncherWindow, dot_color
from wwmit.launcher import Report
from wwmit.theme import NEUTRAL, OK, WARNING

GAME = Path("C:/Giochi/Where Winds Meet")
DIFFERENT = "Il gioco ha una versione diversa dalla traduzione: i testi nuovi restano in inglese"


class FakeLauncher:
    def __init__(self, game: Path | None, report: Report) -> None:
        self._game = game
        self._report = report
        self.valid_game: Path | None = None
        self.search_result: Path | None = None

    def game(self) -> Path | None:
        return self._game

    def report(self) -> Report:
        return self._report

    def warning_accepted(self) -> bool:
        return True

    def choose(self, path: Path) -> None:
        if self.valid_game is None or path != self.valid_game:
            raise gui.LauncherError("In questa cartella non c'è Where Winds Meet: scegliere la cartella giusta.")
        self._game = path
        self._report = Report("Versione compatibile", True, "Patch non applicata", False)

    def search(self) -> Path | None:
        if self.search_result is not None:
            self._game = self.search_result
            self._report = Report("Versione compatibile", True, "Patch non applicata", False)
        return self.search_result


class DotColorTest(unittest.TestCase):
    def test_dot_color_follows_the_state(self) -> None:
        self.assertEqual(dot_color(True), OK)
        self.assertEqual(dot_color(False), WARNING)
        self.assertEqual(dot_color(None), NEUTRAL)


class LauncherWindowTest(unittest.TestCase):
    def setUp(self) -> None:
        try:
            self.root = tk.Tk()
        except tk.TclError as error:
            self.skipTest(f"Tk non disponibile: {error}")
        self.addCleanup(self._close_root)
        self.root.withdraw()

    def _close_root(self) -> None:
        # Le richieste "after" pendenti (il polling) farebbero errore sulla finestra già chiusa.
        for job in self.root.tk.splitlist(self.root.tk.call("after", "info")):
            self.root.after_cancel(job)
        self.root.destroy()

    def _window(self, game: Path | None, report: Report) -> LauncherWindow:
        window = LauncherWindow(self.root, FakeLauncher(game, report))
        deadline = time.monotonic() + 5
        while window.version_text.get() == "…":
            if time.monotonic() > deadline:
                self.fail("il primo rapporto non è arrivato")
            self.root.update()
            time.sleep(0.01)
        return window

    def _widget_texts(self) -> list[str]:
        texts: list[str] = []

        def walk(widget: tk.Misc) -> None:
            for option in ("text", "textvariable"):
                try:
                    value = str(widget.cget(option))
                except tk.TclError:
                    continue
                if option == "textvariable" and value:
                    value = str(self.root.getvar(value))
                texts.append(value)
            for child in widget.winfo_children():
                walk(child)

        walk(self.root)
        return texts

    def test_status_texts_and_dots_when_applied_and_compatible(self) -> None:
        window = self._window(GAME, Report("Versione compatibile", True, "Patch applicata", True))
        self.assertEqual(window.game_text.get(), str(GAME))
        self.assertEqual(window.version_text.get(), "Versione compatibile")
        self.assertEqual(window.patch_text.get(), "Patch applicata")
        self.assertEqual(window.version_dot.color, OK)
        self.assertEqual(window.patch_dot.color, OK)
        self.assertFalse(any("%" in text for text in self._widget_texts()))

    def test_status_dots_warn_when_not_applied_and_version_differs(self) -> None:
        window = self._window(GAME, Report(DIFFERENT, False, "Patch non applicata", False))
        self.assertEqual(window.version_text.get(), DIFFERENT)
        self.assertEqual(window.patch_text.get(), "Patch non applicata")
        self.assertEqual(window.version_dot.color, WARNING)
        self.assertEqual(window.patch_dot.color, WARNING)
        self.assertFalse(any("%" in text for text in self._widget_texts()))

    def test_status_dots_neutral_without_game(self) -> None:
        window = self._window(None, Report("Versione non verificabile", None, "Gioco non trovato", False))
        self.assertEqual(window.game_text.get(), "non trovato")
        self.assertEqual(window.version_dot.color, NEUTRAL)
        self.assertEqual(window.patch_dot.color, NEUTRAL)
        self.assertEqual(window.message_text.get(), NOT_FOUND_HINT)
        self.assertFalse(any("%" in text for text in self._widget_texts()))

    def _wait_for(self, predicate) -> None:
        deadline = time.monotonic() + 5
        while not predicate():
            if time.monotonic() > deadline:
                self.fail("aggiornamento non arrivato")
            self.root.update()
            time.sleep(0.01)

    def test_choosing_correct_folder_clears_old_folder_error(self) -> None:
        launcher = FakeLauncher(None, Report("Versione non verificabile", None, "Gioco non trovato", False))
        launcher.valid_game = GAME
        window = self._window(launcher._game, launcher._report)
        window.launcher = launcher
        wrong = Path("C:/cartella/sbagliata")
        with mock.patch.object(gui.filedialog, "askdirectory", return_value=str(wrong)):
            window._on_change()
        self.assertIn("In questa cartella", window.message_text.get())
        self.assertEqual(window.game_text.get(), str(wrong))
        with mock.patch.object(gui.filedialog, "askdirectory", return_value=str(GAME)):
            window._on_change()
        self._wait_for(lambda: window.game_text.get() == str(GAME))
        self.assertEqual(window.message_text.get(), "")
        self.assertEqual(window.patch_text.get(), "Patch non applicata")

    def test_search_button_finds_game_and_clears_message(self) -> None:
        launcher = FakeLauncher(None, Report("Versione non verificabile", None, "Gioco non trovato", False))
        launcher.search_result = GAME
        window = self._window(launcher._game, launcher._report)
        window.launcher = launcher
        window._on_search()
        self._wait_for(lambda: window.game_text.get() == str(GAME))
        self.assertEqual(window.message_text.get(), "")
        self.assertEqual(window.patch_text.get(), "Patch non applicata")


class SingleInstanceTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "mutex con nome solo su Windows")
    def test_second_claim_on_same_name_is_refused(self) -> None:
        name = f"Local\\WWM-Italiano-test-{uuid.uuid4().hex}"
        self.assertTrue(gui.claim_single_instance(name))
        self.assertFalse(gui.claim_single_instance(name))

    def test_outside_windows_start_is_allowed(self) -> None:
        with mock.patch.object(gui.sys, "platform", "linux"):
            self.assertTrue(gui.claim_single_instance("WWM-Italiano-test-linux"))
            self.assertTrue(gui.claim_single_instance("WWM-Italiano-test-linux"))

    def test_mutex_failure_allows_start(self) -> None:
        with mock.patch.object(gui.sys, "platform", "win32"), \
                mock.patch.object(gui.ctypes, "WinDLL", side_effect=OSError, create=True):
            self.assertTrue(gui.claim_single_instance("WWM-Italiano-test-errore"))

    def test_second_copy_shows_message_and_does_not_start(self) -> None:
        with mock.patch.object(gui, "_enable_dpi_awareness"), \
                mock.patch.object(gui, "claim_single_instance", return_value=False), \
                mock.patch.object(gui.messagebox, "showinfo") as shown, \
                mock.patch.object(gui.tk, "Tk") as tk_root, \
                mock.patch.object(gui, "LauncherWindow") as window:
            gui.main()
        shown.assert_called_once()
        window.assert_not_called()
        tk_root.return_value.mainloop.assert_not_called()


class IconTest(unittest.TestCase):
    def test_shipped_icon_is_an_ico_with_all_sizes(self) -> None:
        from wwmit.gui import icon_path

        data = icon_path().read_bytes()
        self.assertEqual(data[:4], bytes((0, 0, 1, 0)))
        self.assertEqual(int.from_bytes(data[4:6], "little"), 7)


if __name__ == "__main__":
    unittest.main()
