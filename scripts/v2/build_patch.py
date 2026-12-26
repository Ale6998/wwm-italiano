"""Applica le traduzioni italiane agli originali v2 e scrive i file già pronti per il pack v2.

Uso: .venv\\Scripts\\python.exe scripts\\v2\\build_patch.py --originals work\\backup26 --entries work\\26\\traduzione-it.wwmit --out work\\full26
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.v2.v2file import V2, backup_path, load_keystream
from wwmit.db import translatable
from wwmit.install import TARGETS
from wwmit.pack import read_pack, source_key

DEFAULT_WORK = ROOT / "work"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--originals", type=Path, required=True)
    parser.add_argument("--entries", type=Path, required=True, help="pack v1 con le impronte (python -m wwmit pack)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--keystream", type=Path, default=DEFAULT_WORK / "re25_keys" / "keystream_v2.bin")
    args = parser.parse_args(argv)
    t0 = time.time()
    ks = load_keystream(args.keystream)
    pack = read_pack(args.entries)
    print("pack entries", len(pack.entries), "build", pack.game_build, flush=True)
    objs: dict[str, V2] = {}
    strings_by_rel: dict[str, dict[int, str]] = {}
    for rel in TARGETS:
        data = backup_path(args.originals, rel).read_bytes()
        print("leggo originale", rel, len(data), flush=True)
        obj = V2(rel, data, ks)
        objs[rel] = obj
        strings_by_rel[rel] = obj.strings()
        print("  id/testi", len(strings_by_rel[rel]), "dict", obj.dict_id.hex(), "blocchi", obj.count, flush=True)
    effective: dict[int, str] = {}
    for rel in TARGETS:
        effective.update(strings_by_rel[rel])
    cache: dict[str, str | None] = {}

    def italian_for(src: str) -> str | None:
        if src in cache:
            return cache[src]
        val = pack.entries.get(source_key(src)) if translatable(src) else None
        cache[src] = val
        return val

    args.out.mkdir(parents=True, exist_ok=True)
    stats: dict[str, dict[str, int]] = {}
    for rel in TARGETS:
        replacements: dict[int, str] = {}
        translatable_ids = 0
        new_sources: set[str] = set()
        for ident in strings_by_rel[rel]:
            src = effective[ident]
            val = italian_for(src)
            if translatable(src):
                translatable_ids += 1
                if val is not None:
                    replacements[ident] = val
                else:
                    new_sources.add(src)
        print("patch", rel, "id", len(strings_by_rel[rel]), "traducibili", translatable_ids,
              "sostituzioni", len(replacements), "fonti nuove", len(new_sources), flush=True)
        t1 = time.time()
        patched = objs[rel].patch(replacements)
        print("  scritto bytes", len(patched), "in", round(time.time() - t1, 1), "s", flush=True)
        dst = args.out / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(patched)
        stats[rel] = {
            "ids": len(strings_by_rel[rel]),
            "translatable_ids": translatable_ids,
            "replacements": len(replacements),
            "new_distinct_sources": len(new_sources),
            "output_bytes": len(patched),
        }
        (args.out / (Path(rel).name + ".new_sources." + rel.split("/")[0] + ".txt")).write_text(
            "\n".join(sorted(new_sources)), encoding="utf-8")
    (args.out / "stats.json").write_text(json.dumps(stats, indent=2, ensure_ascii=False), encoding="utf-8")
    print("fatto in", round(time.time() - t0, 1), "s")
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
