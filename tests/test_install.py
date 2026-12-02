import contextlib
import hashlib
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from wwmit import install
from wwmit.install import TARGETS, InstallError, originals, restore

REAL_REPLACE = os.replace
REL1, REL2, REL3 = TARGETS


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tree(root: Path) -> dict[str, bytes]:
    return {str(p): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@contextlib.contextmanager
def hooked_replace(game: Path, action):
    """Chiama `action(n)` prima di ogni sostituzione di un file del gioco (n = 1, 2, ...)."""
    calls: list[Path] = []

    def fake(src, dst):
        if Path(dst).is_relative_to(game):
            calls.append(Path(dst))
            action(len(calls))
        return REAL_REPLACE(src, dst)

    with mock.patch.object(install.os, "replace", new=fake):
        yield calls


class InstallTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.game = root / "game"
        self.work = root / "work"
        self.built = root / "built"
        self.originals_bytes = {}
        self.built_bytes = {}
        for rel in TARGETS:
            original = f"original {rel}".encode()
            translated = f"italiano {rel}".encode()
            self.originals_bytes[rel] = original
            self.built_bytes[rel] = translated
            self._write(self.game / rel, original)
            self._write(self.built / rel, translated)
        self.expected = {rel: sha(data) for rel, data in self.originals_bytes.items()}

    @staticmethod
    def _write(path: Path, data: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def _install(self, dry_run: bool = False) -> None:
        install.install(self.game, self.work, self.built, self.expected, dry_run)

    def _assert_game_original(self) -> None:
        for rel in TARGETS:
            with self.subTest(rel=rel):
                self.assertEqual((self.game / rel).read_bytes(), self.originals_bytes[rel])

    def test_install_then_restore_is_byte_identical(self) -> None:
        self._install()
        for rel in TARGETS:
            self.assertEqual((self.game / rel).read_bytes(), self.built_bytes[rel])
        self.assertEqual(restore(self.game, self.work), [])
        self._assert_game_original()

    def test_dry_run_writes_nothing(self) -> None:
        before = tree(Path(self._tmp.name))
        self._install(dry_run=True)
        self.assertEqual(tree(Path(self._tmp.name)), before)
        self.assertFalse(self.work.exists())

    def test_unknown_game_file_is_refused(self) -> None:
        self._write(self.game / REL1, b"cambiato da Steam")
        with self.assertRaises(InstallError):
            self._install()
        self.assertEqual((self.game / REL2).read_bytes(), self.originals_bytes[REL2])
        self.assertFalse((self.work / "state.json").exists())

    def test_failure_midway_restores_originals(self) -> None:
        def fail_second(n: int) -> None:
            if n == 2:
                raise OSError("disco pieno")

        with hooked_replace(self.game, fail_second):
            with self.assertRaises(InstallError):
                self._install()
        self._assert_game_original()
        self.assertEqual(restore(self.game, self.work), [])

    def test_interrupt_midway_rolls_back(self) -> None:
        def interrupt_second(n: int) -> None:
            if n == 2:
                raise KeyboardInterrupt

        with hooked_replace(self.game, interrupt_second):
            with self.assertRaises(KeyboardInterrupt):
                self._install()
        self._assert_game_original()

    def test_state_is_written_before_first_replacement(self) -> None:
        outputs = {sha(data) for data in self.built_bytes.values()}

        def check_state(n: int) -> None:
            if n == 1:
                state = json.loads((self.work / "state.json").read_text(encoding="utf-8"))
                recorded = {o for record in state["targets"].values() for o in record["outputs"]}
                self.assertEqual(recorded, outputs)

        with hooked_replace(self.game, check_state):
            self._install()

    def test_killed_midway_then_restore_gives_originals(self) -> None:
        def interrupt_second(n: int) -> None:
            if n == 2:
                raise KeyboardInterrupt

        # Simula un processo ucciso: nessun ripristino automatico durante l'installazione.
        with mock.patch("wwmit.install.restore", return_value=[]):
            with hooked_replace(self.game, interrupt_second):
                with self.assertRaises(KeyboardInterrupt):
                    self._install()
        self.assertEqual((self.game / REL1).read_bytes(), self.built_bytes[REL1])
        self.assertEqual(restore(self.game, self.work), [])
        self._assert_game_original()

    def test_no_space_is_refused(self) -> None:
        with mock.patch("wwmit.install._free_bytes", return_value=0):
            with self.assertRaises(InstallError):
                self._install()
        self._assert_game_original()
        self.assertFalse(self.work.exists())

    def test_read_only_target_is_refused(self) -> None:
        path = self.game / REL1
        os.chmod(path, stat.S_IREAD)
        self.addCleanup(os.chmod, path, stat.S_IREAD | stat.S_IWRITE)
        with self.assertRaises(InstallError):
            self._install()
        self._assert_game_original()

    def test_restore_leaves_updated_file_alone(self) -> None:
        self._install()
        self._write(self.game / REL1, b"aggiornato da Steam")
        self.assertEqual(restore(self.game, self.work), [REL1])
        self.assertEqual((self.game / REL1).read_bytes(), b"aggiornato da Steam")
        self.assertEqual((self.game / REL2).read_bytes(), self.originals_bytes[REL2])

    def test_backup_with_wrong_content_is_refused(self) -> None:
        self._write(self.work / "backup" / self.expected[REL1], b"sbagliato")
        with self.assertRaises(InstallError):
            self._install()
        self._assert_game_original()

    def test_only_expected_targets_are_installed(self) -> None:
        expected = {REL1: self.expected[REL1]}
        install.install(self.game, self.work, self.built, expected, False)
        self.assertEqual((self.game / REL1).read_bytes(), self.built_bytes[REL1])
        self.assertEqual((self.game / REL2).read_bytes(), self.originals_bytes[REL2])

    def test_unknown_target_is_refused(self) -> None:
        expected = {"Altro/file": "0" * 64}
        with self.assertRaises(InstallError):
            install.install(self.game, self.work, self.built, expected, False)

    def test_originals_returns_backups_for_translated_files(self) -> None:
        self._install()
        found = originals(self.game, self.work)
        self.assertEqual(set(found), set(TARGETS))
        for rel in TARGETS:
            self.assertEqual(found[rel].read_bytes(), self.originals_bytes[rel])

    def test_originals_refuses_translated_file_without_backup(self) -> None:
        self._install()
        (self.work / "backup" / self.expected[REL1]).unlink()
        with self.assertRaises(InstallError):
            originals(self.game, self.work)

    def test_originals_skips_missing_target(self) -> None:
        (self.game / REL3).unlink()
        self.assertEqual(set(originals(self.game, self.work)), {REL1, REL2})

    def test_restore_refuses_missing_backup_without_touching_game(self) -> None:
        self._install()
        for digest in self.expected.values():
            (self.work / "backup" / digest).unlink()
        with self.assertRaises(InstallError):
            restore(self.game, self.work)
        for rel in TARGETS:
            self.assertEqual((self.game / rel).read_bytes(), self.built_bytes[rel])

    def test_planted_hard_links_at_temp_paths_are_not_written_through(self) -> None:
        outside = Path(self._tmp.name) / "fuori"
        outside.mkdir()
        temp_paths = [
            install._temp_next_to(self.game / REL1),
            self.work / "backup" / (self.expected[REL1] + install.TMP_SUFFIX),
            self.work / ("state.json" + install.TMP_SUFFIX),
        ]
        victims = []
        for index, path in enumerate(temp_paths):
            victim = outside / f"vittima{index}.bin"
            victim.write_bytes(b"file esterno")
            path.parent.mkdir(parents=True, exist_ok=True)
            os.link(victim, path)
            victims.append(victim)
        self._install()
        for victim in victims:
            with self.subTest(victim=victim.name):
                self.assertEqual(victim.read_bytes(), b"file esterno")
        for rel in TARGETS:
            with self.subTest(rel=rel):
                self.assertEqual((self.game / rel).read_bytes(), self.built_bytes[rel])

    def test_valid_state_is_loaded(self) -> None:
        self.work.mkdir(parents=True, exist_ok=True)
        state = {"targets": {REL1: {"original": "a", "outputs": ["b"]}}}
        (self.work / "state.json").write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual(install.load_state(self.work), state)

    def test_malformed_state_is_refused_with_steam_hint(self) -> None:
        bad_states = {
            "non è un oggetto": [1, 2],
            "senza targets": {},
            "targets non è un oggetto": {"targets": []},
            "record non è un oggetto": {"targets": {REL1: "x"}},
            "original mancante": {"targets": {REL1: {"outputs": []}}},
            "original non è testo": {"targets": {REL1: {"original": 5, "outputs": []}}},
            "outputs non è una lista": {"targets": {REL1: {"original": "a", "outputs": "b"}}},
            "output non è testo": {"targets": {REL1: {"original": "a", "outputs": [1]}}},
        }
        self.work.mkdir(parents=True, exist_ok=True)
        for name, state in bad_states.items():
            with self.subTest(case=name):
                (self.work / "state.json").write_text(json.dumps(state), encoding="utf-8")
                with self.assertRaisesRegex(InstallError, "Steam"):
                    install.load_state(self.work)

    def test_deeply_nested_state_is_refused(self) -> None:
        self.work.mkdir(parents=True, exist_ok=True)
        (self.work / "state.json").write_text("[" * 200000 + "]" * 200000, encoding="utf-8")
        with self.assertRaises(InstallError):
            install.load_state(self.work)


if __name__ == "__main__":
    unittest.main()
