import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from wwmit import gamedir
from wwmit.gamedir import find_game, game_running, is_game_dir, resolve_game_dir, search_game, steam_build
from wwmit.install import TARGETS

GAME_FOLDER = "Where Winds Meet"


def make_game(library: Path, installdir: str = GAME_FOLDER) -> Path:
    """Cartella del gioco finta dentro una libreria Steam, con il suo manifest."""
    steamapps = library / "steamapps"
    game = steamapps / "common" / installdir
    (game / TARGETS[0]).parent.mkdir(parents=True, exist_ok=True)
    (game / TARGETS[0]).write_bytes(b"originale")
    steamapps.mkdir(parents=True, exist_ok=True)
    (steamapps / "appmanifest_3564740.acf").write_text(
        f'"AppState"\n{{\n\t"appid"\t\t"3564740"\n\t"installdir"\t\t"{installdir}"\n}}\n', encoding="utf-8"
    )
    return game


def write_vdf(steam: Path, libraries: list[Path]) -> None:
    """libraryfolders.vdf nel formato di Steam: i backslash nei percorsi sono raddoppiati."""
    entries = "\n".join(
        f'    "{index}"\n    {{\n        "path"\t\t"{str(library).replace(chr(92), chr(92) * 2)}"\n    }}'
        for index, library in enumerate(libraries)
    )
    (steam / "steamapps").mkdir(parents=True, exist_ok=True)
    (steam / "steamapps" / "libraryfolders.vdf").write_text(f'"libraryfolders"\n{{\n{entries}\n}}\n', encoding="utf-8")


class FindGameTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.steam = self.root / "Steam"
        self.steam.mkdir()

    def test_find_game_in_second_library_with_spaces_and_accents(self) -> None:
        second = self.root / "Giochi Àccentati" / "Steam Library"
        game = make_game(second)
        write_vdf(self.steam, [self.steam, second])
        self.assertEqual(find_game(self.steam), game)

    def test_find_game_missing_vdf_returns_none(self) -> None:
        make_game(self.root / "altra")
        self.assertIsNone(find_game(self.steam))

    def test_installdir_from_manifest_is_used(self) -> None:
        game = make_game(self.steam, installdir="WWM Personalizzato")
        self.assertEqual(find_game(self.steam), game)

    def test_corrupt_vdf_does_not_raise(self) -> None:
        (self.steam / "steamapps").mkdir()
        (self.steam / "steamapps" / "libraryfolders.vdf").write_bytes(b"\xff\xfe{{{ garbage \"path\"")
        self.assertIsNone(find_game(self.steam))

    def test_registry_is_read_only_when_steam_root_is_none(self) -> None:
        game = make_game(self.steam)
        with mock.patch.object(gamedir, "_steam_root_from_registry", side_effect=AssertionError) as registry:
            registry.side_effect = None
            registry.return_value = None
            self.assertEqual(find_game(self.steam), game)
            registry.assert_not_called()
            self.assertIsNone(find_game())
            registry.assert_called_once()

    def test_is_game_dir(self) -> None:
        game = make_game(self.steam)
        self.assertTrue(is_game_dir(game))
        self.assertFalse(is_game_dir(self.root / "vuota"))

    def test_is_game_dir_accepts_v25_v2_locale_layout(self) -> None:
        game = self.root / "gioco 2.5"
        target = game / "Package" / "HD" / "oversea" / "v2" / "locale" / "translate_words_map_en"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"originale")
        self.assertTrue(is_game_dir(game))


class SearchGameTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def _make_game_at(self, folder: Path) -> Path:
        target = folder / TARGETS[0]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"originale")
        return folder

    def test_search_finds_nested_game_folder(self) -> None:
        game = self._make_game_at(self.root / "Giochi" / "SteamLibrary" / "steamapps" / "common" / "Where Winds Meet")
        self.assertEqual(search_game([self.root]), game)

    def test_search_skips_system_folders(self) -> None:
        self._make_game_at(self.root / "Windows" / "Where Winds Meet")
        game = self._make_game_at(self.root / "Giochi" / "Where Winds Meet")
        self.assertEqual(search_game([self.root]), game)

    def test_search_returns_none_when_missing_and_skips_unreadable(self) -> None:
        empty = self.root / "vuota"
        empty.mkdir()
        with mock.patch.object(gamedir.os, "scandir", side_effect=PermissionError):
            self.assertIsNone(search_game([empty]))


class ResolveGameDirTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.library = self.root / "Giochi Àccentati" / "Steam Library"
        self.game = make_game(self.library)

    def test_resolves_picked_subfolder_to_its_parent_game(self) -> None:
        self.assertEqual(resolve_game_dir(self.game / "Package" / "HD"), self.game)

    def test_resolves_library_root_steamapps_and_common(self) -> None:
        self.assertEqual(resolve_game_dir(self.library), self.game)
        self.assertEqual(resolve_game_dir(self.library / "steamapps"), self.game)
        self.assertEqual(resolve_game_dir(self.library / "steamapps" / "common"), self.game)

    def test_resolves_game_folder_renamed_in_library(self) -> None:
        renamed = make_game(self.root / "Altra Libreria", installdir="Cartella Rinominata")
        self.assertEqual(resolve_game_dir(self.root / "Altra Libreria"), renamed)

    def test_nearest_eight_parents_only(self) -> None:
        deep = self.game.joinpath(*[f"a{level}" for level in range(1, 9)])
        too_deep = self.game.joinpath(*[f"b{level}" for level in range(1, 10)])
        deep.mkdir(parents=True)
        too_deep.mkdir(parents=True)
        self.assertEqual(resolve_game_dir(deep), self.game)
        self.assertIsNone(resolve_game_dir(too_deep))

    def test_unrelated_folder_returns_none(self) -> None:
        unrelated = self.root / "documenti" / "altro"
        (unrelated / "sotto").mkdir(parents=True)
        self.assertIsNone(resolve_game_dir(unrelated))
        self.assertIsNone(resolve_game_dir(self.root / "non esiste"))

    def test_unreadable_folder_is_skipped(self) -> None:
        with mock.patch.object(Path, "iterdir", side_effect=PermissionError):
            self.assertIsNone(resolve_game_dir(self.library))


class SteamBuildTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.steamapps = Path(self._tmp.name) / "steamapps"
        self.game = self.steamapps / "common" / GAME_FOLDER

    def test_steam_build_reads_buildid_from_manifest(self) -> None:
        self.steamapps.mkdir(parents=True)
        (self.steamapps / "appmanifest_3564740.acf").write_text(
            '"AppState"\n{\n\t"appid"\t\t"3564740"\n\t"buildid"\t\t"123456"\n}\n', encoding="utf-8"
        )
        self.assertEqual(steam_build(self.game), "123456")

    def test_steam_build_missing_or_unreadable_is_none(self) -> None:
        self.assertIsNone(steam_build(self.game))
        self.steamapps.mkdir(parents=True)
        manifest = self.steamapps / "appmanifest_3564740.acf"
        manifest.write_bytes(b"\xff\xfe garbage senza build")
        self.assertIsNone(steam_build(self.game))
        manifest.write_text('"AppState"\n{\n\t"appid"\t\t"3564740"\n}\n', encoding="utf-8")
        self.assertIsNone(steam_build(self.game))


class GameRunningTest(unittest.TestCase):
    def test_game_running_matches_only_inside_folder(self) -> None:
        game = Path("C:/Giochi/Where Winds Meet")
        cases = {
            "C:/Giochi/Where Winds Meet/WhereWindsMeet.exe": True,
            "c:/giochi/where winds meet/sottocartella/x.exe": True,
            "C:/Giochi/Where Winds Meet 2/WhereWindsMeet.exe": False,
            "C:/Giochi/Altro/altro.exe": False,
        }
        for image, expected in cases.items():
            with self.subTest(image=image):
                self.assertEqual(game_running(game, lambda image=image: [image]), expected)

    def test_game_running_default_sees_this_process(self) -> None:
        if sys.platform != "win32":
            self.skipTest("controllo dei processi solo su Windows")
        self.assertTrue(game_running(Path(sys.executable).parent))

    def test_game_running_follows_folder_links(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            real = Path(tmp) / "reale"
            (real / "Where Winds Meet").mkdir(parents=True)
            link = Path(tmp) / "collegamento"
            done = subprocess.run(
                ["cmd", "/c", "mklink", "/J", str(link), str(real)], capture_output=True, check=False,
            )
            if done.returncode != 0:
                self.skipTest("giunzioni di cartella non disponibili")
            game_by_link = link / "Where Winds Meet"
            image_in_real = str(real / "Where Winds Meet" / "WhereWindsMeet.exe")
            self.assertTrue(game_running(game_by_link, lambda: [image_in_real]))
            self.assertTrue(game_running(real / "Where Winds Meet", lambda: [str(game_by_link / "WhereWindsMeet.exe")]))


if __name__ == "__main__":
    unittest.main()
