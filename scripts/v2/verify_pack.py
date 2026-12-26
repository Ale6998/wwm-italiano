"""Verifica un pack v2: hash, decodifica, sostituzioni attese e prova apply/restore su gioco finto.

Uso: .venv\\Scripts\\python.exe scripts\\v2\\verify_pack.py --pack work\\traduzione-it.wwmit --entries work\\26\\traduzione-it.wwmit --originals work\\backup26 --built work\\full26 --fake-install
"""
from __future__ import annotations

import argparse
import hashlib
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.v2.v2file import V2, backup_path, load_keystream
from wwmit.apply import apply_pack, game_state, GameState
from wwmit.db import translatable
from wwmit.install import TARGETS, restore
from wwmit.pack import read_pack, source_key

DEFAULT_WORK = ROOT / "work"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack", type=Path, required=True)
    parser.add_argument("--entries", type=Path, default=None, help="pack v1 delle impronte, per verificare i testi")
    parser.add_argument("--originals", type=Path, required=True)
    parser.add_argument("--built", type=Path, default=None)
    parser.add_argument("--keystream", type=Path, default=DEFAULT_WORK / "re25_keys" / "keystream_v2.bin")
    parser.add_argument("--fake-install", action="store_true", help="prova installazione e ripristino su un gioco finto")
    args = parser.parse_args(argv)
    pack = read_pack(args.pack)
    assert set(pack.files or {}) == set(TARGETS), "il pack non contiene esattamente i 3 file attesi"
    assert set(pack.original_hashes or {}) == set(TARGETS), "hash degli originali mancanti nel pack"
    for rel in TARGETS:
        orig = backup_path(args.originals, rel)
        digest = hashlib.sha256(orig.read_bytes()).hexdigest()
        assert pack.original_hashes[rel] == digest, (rel, pack.original_hashes[rel], digest)
        if args.built is not None:
            assert pack.files[rel] == (args.built / rel).read_bytes(), f"{rel}: file diverso da {args.built / rel}"
    print("pack: build", pack.game_build, "file e hash originali OK")

    ks = load_keystream(args.keystream)
    orig_strings: dict[str, dict[int, str]] = {}
    patched_strings: dict[str, dict[int, str]] = {}
    for rel in TARGETS:
        orig = V2(rel, backup_path(args.originals, rel).read_bytes(), ks)
        patched = V2(rel, pack.files[rel], ks)
        assert patched.ds == orig.ds and patched.dict_id == orig.dict_id, rel
        orig_strings[rel] = orig.strings()
        patched_strings[rel] = patched.strings()
        assert set(orig_strings[rel]) == set(patched_strings[rel]), rel
    if args.entries is not None:
        entries = read_pack(args.entries).entries
        effective: dict[int, str] = {}
        for rel in TARGETS:
            effective.update(orig_strings[rel])
        for rel in TARGETS:
            replaced = 0
            for ident, src in orig_strings[rel].items():
                eff = effective[ident]
                key = source_key(eff)
                if translatable(eff) and key in entries:
                    expected = entries[key]
                    replaced += 1
                else:
                    expected = src
                assert patched_strings[rel][ident] == expected, (rel, ident)
            print(f"{rel}: {len(orig_strings[rel])} id verificati, {replaced} sostituzioni")
    else:
        for rel in TARGETS:
            print(f"{rel}: {len(orig_strings[rel])} id decodificati (contenuti non confrontati: manca --entries)")

    if args.fake_install:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake = tmp_path / "game"
            data = tmp_path / "data"
            for rel in TARGETS:
                dst = fake.joinpath(*rel.split("/"))
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(backup_path(args.originals, rel), dst)
            apply_pack(fake, data, pack)
            for rel in TARGETS:
                assert hashlib.sha256(fake.joinpath(*rel.split("/")).read_bytes()).hexdigest() == \
                    hashlib.sha256(pack.files[rel]).hexdigest(), rel
            assert game_state(fake, data) == GameState.INSTALLED
            left = restore(fake, data)
            assert left == [], left
            for rel in TARGETS:
                assert hashlib.sha256(fake.joinpath(*rel.split("/")).read_bytes()).hexdigest() == \
                    pack.original_hashes[rel], rel
            assert game_state(fake, data) == GameState.NOT_INSTALLED
        print("prova installazione/ripristino su gioco finto: OK")
    print("VERIFICA COMPLETATA")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
