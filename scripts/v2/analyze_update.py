"""Confronta un aggiornamento del gioco (file v2) con il backup precedente e trova le fonti da tradurre.

Uso: .venv\\Scripts\\python.exe scripts\\v2\\analyze_update.py --old-backup work\\backup26 --out work\\27\\new_sources.json
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.v2.v2file import V2, backup_path, load_keystream
from wwmit.db import translatable
from wwmit.install import TARGETS

DEFAULT_GAME = Path(r"C:\Steam\steamapps\common\Where Winds Meet")
DEFAULT_WORK = ROOT / "work"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=DEFAULT_GAME)
    parser.add_argument("--old-backup", type=Path, required=True)
    parser.add_argument("--keystream", type=Path, default=DEFAULT_WORK / "re25_keys" / "keystream_v2.bin")
    parser.add_argument("--db", type=Path, default=DEFAULT_WORK / "wwmit.db")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    ks = load_keystream(args.keystream)
    conn = sqlite3.connect(args.db)
    translated = {s for (s,) in conn.execute("SELECT source FROM translations WHERE status='ok'")}
    conn.close()

    new_strings: dict[str, dict[int, str]] = {}
    old_strings: dict[str, dict[int, str]] = {}
    for rel in TARGETS:
        new_path = args.game.joinpath(*rel.split("/"))
        old_path = backup_path(args.old_backup, rel)
        new_obj = V2(rel, new_path.read_bytes(), ks)
        old_obj = V2(rel, old_path.read_bytes(), ks)
        new_s = new_obj.strings()
        old_s = old_obj.strings()
        new_strings[rel] = new_s
        old_strings[rel] = old_s
        print(f"{rel}: nuovo {len(new_s)} id / {new_obj.count} blocchi dict {new_obj.dict_id.hex()} ds {new_obj.ds}; "
              f"vecchio {len(old_s)} id / {old_obj.count} blocchi dict {old_obj.dict_id.hex()} ds {old_obj.ds}")

    new_eff: dict[int, str] = {}
    old_eff: dict[int, str] = {}
    for rel in TARGETS:
        new_eff.update(new_strings[rel])
        old_eff.update(old_strings[rel])
    new_ids, old_ids = set(new_eff), set(old_eff)
    added, removed = new_ids - old_ids, old_ids - new_ids
    changed = {i for i in new_ids & old_ids if new_eff[i] != old_eff[i]}
    print(f"id: nuovi {len(added)}, rimossi {len(removed)}, testo cambiato {len(changed)}, invariati "
          f"{len(new_ids & old_ids) - len(changed)}")
    new_sources = set(new_eff.values())
    old_sources = set(old_eff.values())
    new_translatable = {s for s in new_sources if translatable(s)}
    untranslated = sorted(s for s in new_translatable if s not in translated)
    print(f"fonti distinte: {len(new_sources)} (prima {len(old_sources)}); traducibili {len(new_translatable)}; "
          f"da tradurre {len(untranslated)}")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(untranslated, ensure_ascii=False), encoding="utf-8")
    print("scritto", args.out, len(untranslated), "voci")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
