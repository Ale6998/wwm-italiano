import hashlib
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path

from test_mapfile import META, make_file, text_table
from wwmit.apply import ApplyError, GameState, Result, apply_pack, game_state, keep_reset_target_patched
from wwmit.install import TARGETS, restore
from wwmit.mapfile import read_strings
from wwmit.pack import Pack, source_key

REL1, REL2, REL3 = TARGETS


def rel1_original(extra: list[tuple[int, bytes]] | None = None) -> bytes:
    entries = [(16, b"Settings"), (17, b"Esci"), (18, b"Ready")] + (extra or [])
    return make_file([META, text_table(entries), text_table([(32, b"Esci")])], [False, True, True])


def localdata_original() -> bytes:
    """LocalData con testi traducibili: il gioco lo riporta a questo contenuto a ogni avvio."""
    return make_file([META, text_table([(16, b"Settings"), (40, b"Esci")])], [False, True])


class ApplyTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.game = root / "game"
        self.data = root / "data"
        self.originals_bytes = {
            REL1: rel1_original(),
            REL2: make_file([META, text_table([(16, b"Settings"), (40, b"Esci")])], [False, True]),
            REL3: make_file([META, text_table([(7, b"\xff\x00")])], [False, True]),
        }
        self._write_game(self.originals_bytes)
        self.pack = Pack(
            created="2026-12-01",
            entries={source_key("Settings"): "Impostazioni", source_key("Esci"): "Uscita"},
        )

    def _write_game(self, files: dict[str, bytes]) -> None:
        for rel, data in files.items():
            path = self.game.joinpath(*rel.split("/"))
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)

    def test_apply_translates_known_texts_only(self) -> None:
        self.assertEqual(apply_pack(self.game, self.data, self.pack), Result(italian=2, english=1))
        self.assertEqual(
            read_strings((self.game / REL1).read_bytes()),
            {16: "Impostazioni", 17: "Uscita", 18: "Ready", 32: "Uscita"},
        )
        self.assertEqual(read_strings((self.game / REL2).read_bytes()), {16: "Impostazioni", 40: "Uscita"})
        self.assertEqual((self.game / REL3).read_bytes(), self.originals_bytes[REL3])

    def test_restore_after_apply_is_byte_identical(self) -> None:
        apply_pack(self.game, self.data, self.pack)
        self.assertEqual(restore(self.game, self.data), [])
        for rel, data in self.originals_bytes.items():
            with self.subTest(rel=rel):
                self.assertEqual((self.game / rel).read_bytes(), data)

    def test_apply_twice_with_newer_pack(self) -> None:
        apply_pack(self.game, self.data, self.pack)
        (self.data / "built" / "stale.txt").write_text("vecchia build", encoding="utf-8")
        newer = Pack(
            created="2026-12-02",
            entries={**self.pack.entries, source_key("Ready"): "Pronto"},
        )
        apply_pack(self.game, self.data, newer)
        self.assertFalse((self.data / "built" / "stale.txt").exists())
        self.assertEqual(read_strings((self.game / REL1).read_bytes())[18], "Pronto")

    def test_one_file_updated_then_reinstall_and_restore_new_original(self) -> None:
        apply_pack(self.game, self.data, self.pack)
        new_original = rel1_original([(19, b"New label")])
        self._write_game({REL1: new_original})
        self.assertEqual(game_state(self.game, self.data), GameState.UPDATED)
        apply_pack(self.game, self.data, self.pack)
        self.assertEqual(
            read_strings((self.game / REL1).read_bytes()),
            {16: "Impostazioni", 17: "Uscita", 18: "Ready", 19: "New label", 32: "Uscita"},
        )
        restore(self.game, self.data)
        self.assertEqual((self.game / REL1).read_bytes(), new_original)
        self.assertEqual((self.game / REL2).read_bytes(), self.originals_bytes[REL2])

    def test_low_coverage_refused_per_file_writes_nothing(self) -> None:
        only_one = Pack(created="2026-12-01", entries={source_key("Settings"): "Impostazioni"})
        with self.assertRaisesRegex(ApplyError, "Steam"):
            apply_pack(self.game, self.data, only_one)
        self.assertFalse(self.data.exists())
        self.assertEqual((self.game / REL1).read_bytes(), self.originals_bytes[REL1])

    def test_lost_data_folder_refuses_translated_files(self) -> None:
        apply_pack(self.game, self.data, self.pack)
        translated = (self.game / REL1).read_bytes()
        shutil.rmtree(self.data)
        with self.assertRaisesRegex(ApplyError, "Steam"):
            apply_pack(self.game, self.data, self.pack)
        self.assertFalse(self.data.exists())
        self.assertEqual((self.game / REL1).read_bytes(), translated)

    def _file_pack(self, files: dict[str, bytes] | None = None, originals: dict[str, str] | None = None) -> Pack:
        files = files or {REL1: b"T1", REL2: b"T2", REL3: b"T3"}
        original_hashes = originals or {
            rel: hashlib.sha256(data).hexdigest() for rel, data in self.originals_bytes.items()
        }
        return Pack(created="2026-12-14", entries={}, files=files, original_hashes=original_hashes)

    def test_file_pack_installs_and_restores(self) -> None:
        result = apply_pack(self.game, self.data, self._file_pack())
        self.assertEqual(result, Result(italian=0, english=0))
        for i, rel in enumerate(TARGETS, 1):
            self.assertEqual((self.game / rel).read_bytes(), f"T{i}".encode())
        self.assertEqual(game_state(self.game, self.data), GameState.INSTALLED)
        self.assertEqual(restore(self.game, self.data), [])
        for rel, data in self.originals_bytes.items():
            self.assertEqual((self.game / rel).read_bytes(), data)

    def test_file_pack_refuses_unknown_game_file(self) -> None:
        pack_v2 = self._file_pack()
        self._write_game({REL1: b"cambiato da Steam"})
        with self.assertRaisesRegex(ApplyError, "Steam"):
            apply_pack(self.game, self.data, pack_v2)
        self.assertFalse(self.data.exists())
        self.assertEqual((self.game / REL2).read_bytes(), self.originals_bytes[REL2])

    def test_file_pack_can_be_reapplied_after_localdata_reset(self) -> None:
        pack_v2 = self._file_pack()
        apply_pack(self.game, self.data, pack_v2)
        self._write_game({REL3: self.originals_bytes[REL3]})
        self.assertEqual(game_state(self.game, self.data), GameState.INSTALLED)
        apply_pack(self.game, self.data, pack_v2)
        self.assertEqual((self.game / REL3).read_bytes(), b"T3")
        self.assertEqual(restore(self.game, self.data), [])
        self.assertEqual((self.game / REL3).read_bytes(), self.originals_bytes[REL3])

    def test_watcher_reapplies_localdata_after_game_restores_original(self) -> None:
        pack_v2 = self._file_pack()
        apply_pack(self.game, self.data, pack_v2)
        self._write_game({REL3: self.originals_bytes[REL3]})
        stop = threading.Event()
        thread = threading.Thread(
            target=keep_reset_target_patched, args=(self.game, pack_v2),
            kwargs={"timeout": 3, "interval": 0.01, "stop_event": stop}, daemon=True,
        )
        thread.start()
        try:
            deadline = time.monotonic() + 2
            while (self.game / REL3).read_bytes() != b"T3":
                if time.monotonic() > deadline:
                    self.fail("LocalData non riapplicato")
                time.sleep(0.01)
        finally:
            stop.set()
            thread.join(timeout=1)

    def test_watcher_leaves_unknown_localdata_alone(self) -> None:
        pack_v2 = self._file_pack()
        apply_pack(self.game, self.data, pack_v2)
        unknown = b"file nuovo del gioco"
        self._write_game({REL3: unknown})
        keep_reset_target_patched(self.game, pack_v2, timeout=0.1, interval=0.01)
        self.assertEqual((self.game / REL3).read_bytes(), unknown)

    def test_restore_after_apply_reads_not_installed(self) -> None:
        # REL3 non ha testi: il suo output coincide con l'originale e non deve far sembrare il gioco "nostro".
        apply_pack(self.game, self.data, self.pack)
        restore(self.game, self.data)
        self.assertEqual(game_state(self.game, self.data), GameState.NOT_INSTALLED)

    def test_game_state(self) -> None:
        self.assertEqual(game_state(self.game.parent / "non-esiste", self.data), GameState.NOT_FOUND)
        self.assertEqual(game_state(self.game, self.data), GameState.NOT_INSTALLED)
        apply_pack(self.game, self.data, self.pack)
        self.assertEqual(game_state(self.game, self.data), GameState.INSTALLED)
        self._write_game({REL1: rel1_original([(19, b"New label")])})
        self.assertEqual(game_state(self.game, self.data), GameState.UPDATED)

    def _with_translatable_localdata(self) -> bytes:
        """Mette in LocalData testi traducibili, così la traduzione lo cambia davvero."""
        original = localdata_original()
        self._write_game({REL3: original})
        return original

    def test_game_state_localdata_reset_by_game_is_installed(self) -> None:
        original = self._with_translatable_localdata()
        apply_pack(self.game, self.data, self.pack)
        self.assertNotEqual((self.game / REL3).read_bytes(), original)
        self._write_game({REL3: original})  # il gioco riporta LocalData all'originale
        self.assertEqual(game_state(self.game, self.data), GameState.INSTALLED)

    def test_game_state_package_reverted_is_updated(self) -> None:
        self._with_translatable_localdata()
        apply_pack(self.game, self.data, self.pack)
        self._write_game({REL1: self.originals_bytes[REL1]})
        self.assertEqual(game_state(self.game, self.data), GameState.UPDATED)

    def test_game_state_localdata_rewritten_by_game_is_installed(self) -> None:
        self._with_translatable_localdata()
        apply_pack(self.game, self.data, self.pack)
        self._write_game({REL3: make_file([META, text_table([(16, b"Settings"), (19, b"Nuovo")])], [False, True])})
        self.assertEqual(game_state(self.game, self.data), GameState.INSTALLED)

    def test_game_state_only_localdata_original_is_not_installed(self) -> None:
        original = self._with_translatable_localdata()
        apply_pack(self.game, self.data, self.pack)
        restore(self.game, self.data)
        only = self.game.parent / "solo-localdata"
        only.joinpath(*REL3.split("/")).parent.mkdir(parents=True, exist_ok=True)
        only.joinpath(*REL3.split("/")).write_bytes(original)
        self.assertEqual(game_state(only, self.data), GameState.NOT_INSTALLED)

    def test_game_state_all_originals_with_localdata_is_not_installed(self) -> None:
        self._with_translatable_localdata()
        apply_pack(self.game, self.data, self.pack)
        restore(self.game, self.data)
        self.assertEqual(game_state(self.game, self.data), GameState.NOT_INSTALLED)

    def test_apply_again_after_game_reset_localdata_is_installed(self) -> None:
        original = self._with_translatable_localdata()
        apply_pack(self.game, self.data, self.pack)
        self._write_game({REL3: original})
        apply_pack(self.game, self.data, self.pack)
        self.assertEqual(game_state(self.game, self.data), GameState.INSTALLED)
        self.assertEqual(read_strings((self.game / REL3).read_bytes()), {16: "Impostazioni", 40: "Uscita"})

    def test_restore_after_game_reset_localdata_is_byte_identical(self) -> None:
        original = self._with_translatable_localdata()
        apply_pack(self.game, self.data, self.pack)
        self._write_game({REL3: original})
        self.assertEqual(restore(self.game, self.data), [])
        expected = {REL1: self.originals_bytes[REL1], REL2: self.originals_bytes[REL2], REL3: original}
        for rel, data in expected.items():
            with self.subTest(rel=rel):
                self.assertEqual((self.game / rel).read_bytes(), data)


if __name__ == "__main__":
    unittest.main()
