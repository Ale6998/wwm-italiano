import contextlib
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import zstandard

from wwmit import pack
from wwmit.__main__ import EXCLUDED_FILE, main
from wwmit.db import SCHEMA
from wwmit.pack import KEY_BYTES, MAGIC, PackError, load_excluded, read_pack, source_key, write_pack

SETTINGS_KEY = source_key("Settings").hex()
READY_KEY = source_key("Ready").hex()


def make_db(path: Path, translations: list[tuple[str, str, str]]) -> None:
    with contextlib.closing(sqlite3.connect(path)) as conn:
        for statement in SCHEMA:
            conn.execute(statement)
        conn.executemany("INSERT INTO translations VALUES (?, ?, 'm', ?)", translations)
        conn.commit()


def payload_of(path: Path) -> bytes:
    return zstandard.ZstdDecompressor().decompress(path.read_bytes()[len(MAGIC):], max_output_size=10**8)


class PackTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.db = self.root / "wwmit.db"
        self.out = self.root / "traduzione-it.wwmit"
        make_db(self.db, [
            ("Settings", "Impostazioni", "ok"),
            ("Esci", "Uscita", "failed"),
            ("Ready", "Pronto", "ok"),
        ])

    def test_source_key_is_first_16_bytes_of_sha256(self) -> None:
        self.assertEqual(source_key("Settings"), hashlib.sha256("Settings".encode("utf-8")).digest()[:16])

    def test_roundtrip_keeps_only_ok(self) -> None:
        self.assertEqual(write_pack(self.db, self.out, "2026-12-01"), 2)
        loaded = read_pack(self.out)
        self.assertEqual(loaded.created, "2026-12-01")
        self.assertEqual(
            dict(loaded.entries),
            {source_key("Settings"): "Impostazioni", source_key("Ready"): "Pronto"},
        )

    def test_pack_contains_no_english(self) -> None:
        write_pack(self.db, self.out, "2026-12-01")
        content = payload_of(self.out)
        self.assertIn("Impostazioni".encode("utf-8"), content)
        self.assertNotIn(b"Settings", content)
        self.assertNotIn(b"Ready", content)

    def test_read_rejects_bad_files(self) -> None:
        write_pack(self.db, self.out, "2026-12-01")
        good = self.out.read_bytes()
        bad_json = [
            b"[1, 2]",
            json.dumps({"version": 1, "created": "x", "entries": []}).encode("utf-8"),
            json.dumps({"version": 1, "created": "x", "entries": {"zz": "Ciao"}}).encode("utf-8"),
            json.dumps({"version": 1, "created": "x", "entries": {"00" * 16: ""}}).encode("utf-8"),
            json.dumps({"version": 1, "entries": {}}).encode("utf-8"),
            json.dumps({"version": 9, "created": "x", "entries": {}}).encode("utf-8"),
            json.dumps({"version": 1, "created": "x", "entries": {"00" * 16: "Ci\ud800ao"}}).encode("utf-8"),
        ]
        cases: dict[str, bytes] = {
            "empty": b"",
            "bad header": b"XXXXXXXX" + good[len(MAGIC):],
            "truncated": good[:-7],
        }
        for index, body in enumerate(bad_json):
            cases[f"bad json {index}"] = MAGIC + zstandard.ZstdCompressor().compress(body)
        for name, data in cases.items():
            with self.subTest(case=name):
                path = self.root / "bad.wwmit"
                path.write_bytes(data)
                with self.assertRaises(PackError):
                    read_pack(path)
        with self.subTest(case="missing"):
            with self.assertRaises(PackError):
                read_pack(self.root / "assente.wwmit")

    def test_decompression_limit_is_enforced(self) -> None:
        write_pack(self.db, self.out, "2026-12-01")
        with mock.patch.object(pack, "MAX_PACK_BYTES", 10):
            with self.assertRaises(PackError):
                read_pack(self.out)

    def test_decompression_limit_is_256_mib(self) -> None:
        self.assertEqual(pack.MAX_PACK_BYTES, 256 * 1024 * 1024)

    def test_deeply_nested_json_is_rejected(self) -> None:
        body = b"[" * 200000 + b"]" * 200000
        self.out.write_bytes(MAGIC + zstandard.ZstdCompressor().compress(body))
        with self.assertRaises(PackError):
            read_pack(self.out)

    def test_write_refuses_text_that_is_not_utf8(self) -> None:
        class FakeConnection:
            def execute(self, sql: str) -> "FakeConnection":
                return self

            def fetchall(self) -> list[tuple[str, str]]:
                return [("Settings", "Ci\ud800ao")]

            def close(self) -> None:
                pass

        with mock.patch.object(pack.sqlite3, "connect", return_value=FakeConnection()):
            with self.assertRaises(PackError):
                write_pack(self.db, self.out, "2026-12-01")
        self.assertFalse(self.out.exists())

    def test_game_build_roundtrip(self) -> None:
        write_pack(self.db, self.out, "2026-12-01", game_build="123456")
        self.assertEqual(read_pack(self.out).game_build, "123456")

    def test_pack_without_game_build_reads_none(self) -> None:
        write_pack(self.db, self.out, "2026-12-01")
        self.assertIsNone(read_pack(self.out).game_build)

    def test_game_build_must_be_text(self) -> None:
        body = {"version": 1, "created": "2026-12-01", "entries": {}, "game_build": 5}
        self.out.write_bytes(MAGIC + zstandard.ZstdCompressor().compress(json.dumps(body).encode("utf-8")))
        with self.assertRaises(PackError):
            read_pack(self.out)

    def test_file_pack_roundtrip_keeps_files_and_originals(self) -> None:
        from wwmit.pack import write_file_pack
        files = {
            "Package/HD/oversea/v2/locale/translate_words_map_en": b"contenuto uno",
            "Package/HD/oversea/v2/locale/translate_words_map_en_diff": b"contenuto due",
        }
        originals = {rel: hashlib.sha256(b"orig " + rel.encode()).hexdigest() for rel in files}
        self.assertEqual(write_file_pack(self.out, "2026-12-14", files, originals, game_build="27220841"), 2)
        loaded = read_pack(self.out)
        self.assertEqual(loaded.created, "2026-12-14")
        self.assertEqual(loaded.game_build, "27220841")
        self.assertEqual(dict(loaded.files), files)
        self.assertEqual(dict(loaded.original_hashes), originals)
        self.assertEqual(dict(loaded.entries), {})
        raw = self.out.read_bytes()
        self.assertTrue(raw.startswith(pack.MAGIC_FILES))
        self.assertIn(b"contenuto uno", raw)

    def test_file_pack_refuses_mismatched_original_hashes(self) -> None:
        from wwmit.pack import write_file_pack
        with self.assertRaises(PackError):
            write_file_pack(self.out, "2026-12-14", {"a": b"x"}, {})
        self.assertFalse(self.out.exists())

    def test_file_pack_read_rejects_truncated_or_corrupted_blob(self) -> None:
        from wwmit.pack import write_file_pack
        files = {"a": b"contenuto"}
        originals = {"a": "0" * 64}
        write_file_pack(self.out, "2026-12-14", files, originals)
        good = self.out.read_bytes()
        for name, data in {"truncated": good[:-1], "corrupted": good[:-len(b"contenuto")] + b"X" * len(b"contenuto")}.items():
            with self.subTest(case=name):
                self.out.write_bytes(data)
                with self.assertRaises(PackError):
                    read_pack(self.out)

    def test_write_refuses_empty_translation(self) -> None:
        make_db(self.root / "vuoto.db", [("Settings", "", "ok")])
        with self.assertRaises(PackError):
            write_pack(self.root / "vuoto.db", self.out, "2026-12-01")

    def test_pack_command_writes_file(self) -> None:
        work = self.root / "work"
        work.mkdir()
        make_db(work / "wwmit.db", [("Settings", "Impostazioni", "ok")])
        out = self.root / "pacchetto.wwmit"
        buffer = io.StringIO()
        with mock.patch("wwmit.__main__.find_game", return_value=None), contextlib.redirect_stdout(buffer):
            code = main(["pack", "--work", str(work), "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertIn("1 testi", buffer.getvalue())
        self.assertEqual(read_pack(out).entries, {source_key("Settings"): "Impostazioni"})
        self.assertIsNone(read_pack(out).game_build)

    def test_pack_command_records_game_build_of_found_game(self) -> None:
        work = self.root / "work"
        work.mkdir()
        make_db(work / "wwmit.db", [("Settings", "Impostazioni", "ok")])
        steamapps = self.root / "steamapps"
        game = steamapps / "common" / "Where Winds Meet"
        game.mkdir(parents=True)
        (steamapps / "appmanifest_3564740.acf").write_text('"buildid"\t\t"987654"\n', encoding="utf-8")
        out = self.root / "pacchetto.wwmit"
        with mock.patch("wwmit.__main__.find_game", return_value=game), contextlib.redirect_stdout(io.StringIO()):
            main(["pack", "--work", str(work), "--out", str(out)])
        self.assertEqual(read_pack(out).game_build, "987654")

    def test_write_leaves_out_excluded_texts(self) -> None:
        excluded = frozenset({source_key("Settings")})
        self.assertEqual(write_pack(self.db, self.out, "2026-12-01", exclude=excluded), 1)
        self.assertEqual(dict(read_pack(self.out).entries), {source_key("Ready"): "Pronto"})

    def test_excluded_text_is_not_in_file(self) -> None:
        write_pack(self.db, self.out, "2026-12-01", exclude=frozenset({source_key("Settings")}))
        self.assertNotIn("Impostazioni".encode("utf-8"), payload_of(self.out))

    def test_pack_command_leaves_out_listed_texts(self) -> None:
        work = self.root / "work"
        work.mkdir()
        make_db(work / "wwmit.db", [("Settings", "Impostazioni", "ok"), ("Ready", "Pronto", "ok")])
        excluded_file = self.root / "escluse.txt"
        excluded_file.write_text(f"# prova\n{SETTINGS_KEY}\n", encoding="utf-8")
        out = self.root / "pacchetto.wwmit"
        with mock.patch("wwmit.__main__.find_game", return_value=None), \
                mock.patch("wwmit.__main__.EXCLUDED_FILE", excluded_file), \
                contextlib.redirect_stdout(io.StringIO()):
            code = main(["pack", "--work", str(work), "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertEqual(dict(read_pack(out).entries), {source_key("Ready"): "Pronto"})

    def test_pack_command_fails_on_bad_or_missing_exclusion_file(self) -> None:
        work = self.root / "work"
        work.mkdir()
        make_db(work / "wwmit.db", [("Settings", "Impostazioni", "ok")])
        bad_file = self.root / "cattivo.txt"
        bad_file.write_text("non esadecimale\n", encoding="utf-8")
        for name, excluded_file in [("bad", bad_file), ("missing", self.root / "assente.txt")]:
            with self.subTest(case=name):
                out = self.root / f"{name}.wwmit"
                errors = io.StringIO()
                with mock.patch("wwmit.__main__.EXCLUDED_FILE", excluded_file), \
                        contextlib.redirect_stderr(errors):
                    code = main(["pack", "--work", str(work), "--out", str(out)])
                self.assertEqual(code, 1)
                self.assertFalse(out.exists())
                self.assertIn("Errore", errors.getvalue())


class LoadExcludedTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "escluse.txt"

    def write(self, text: str) -> None:
        self.path.write_text(text, encoding="utf-8")

    def test_skips_comments_and_blank_lines(self) -> None:
        self.write(f"# commento\n\n{SETTINGS_KEY}\n   \n# altro\n{READY_KEY}\n")
        self.assertEqual(
            load_excluded(self.path),
            frozenset({source_key("Settings"), source_key("Ready")}),
        )

    def test_file_without_keys_gives_empty_set(self) -> None:
        self.write("# solo commenti\n\n")
        self.assertEqual(load_excluded(self.path), frozenset())

    def test_bad_line_raises(self) -> None:
        bad_lines = {
            "too short": "0123",
            "too long": "00" * (KEY_BYTES + 1),
            "not hex": "zz" * KEY_BYTES,
            "inner space": "0123456789abcde 0123456789abcdef",
        }
        for name, line in bad_lines.items():
            with self.subTest(case=name):
                self.write(f"{SETTINGS_KEY}\n{line}\n")
                with self.assertRaises(PackError):
                    load_excluded(self.path)

    def test_non_utf8_raises(self) -> None:
        self.path.write_bytes(b"\xff\xfe\x00")
        with self.assertRaises(PackError):
            load_excluded(self.path)

    def test_missing_file_raises(self) -> None:
        with self.assertRaises(PackError):
            load_excluded(self.path)

    def test_shipped_list_loads(self) -> None:
        self.assertEqual(load_excluded(EXCLUDED_FILE), frozenset({source_key("Quest Details Description")}))


if __name__ == "__main__":
    unittest.main()
