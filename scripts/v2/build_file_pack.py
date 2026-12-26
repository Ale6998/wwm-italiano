"""Crea il pack v2 (file già pronti + hash degli originali attesi) per il launcher.

Uso: .venv\\Scripts\\python.exe scripts\\v2\\build_file_pack.py --originals work\\backup26 --built work\\full26 --out work\\traduzione-it.wwmit
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.v2.v2file import backup_path
from wwmit.gamedir import steam_build
from wwmit.install import TARGETS
from wwmit.pack import write_file_pack

DEFAULT_GAME = Path(r"C:\Steam\steamapps\common\Where Winds Meet")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--originals", type=Path, required=True)
    parser.add_argument("--built", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--created", default=date.today().isoformat())
    parser.add_argument("--game", type=Path, default=DEFAULT_GAME)
    parser.add_argument("--build", default=None, help="buildid Steam (predefinito: letto da Steam)")
    args = parser.parse_args(argv)
    files = {}
    originals = {}
    for rel in TARGETS:
        built_file = args.built / rel
        orig_file = backup_path(args.originals, rel)
        if not built_file.is_file():
            print(f"Errore: manca {built_file}", file=sys.stderr)
            return 1
        if not orig_file.is_file():
            print(f"Errore: manca {orig_file}", file=sys.stderr)
            return 1
        files[rel] = built_file.read_bytes()
        originals[rel] = sha256(orig_file)
    build = args.build if args.build is not None else steam_build(args.game)
    count = write_file_pack(args.out, args.created, files, originals, game_build=build)
    print("scritto", args.out, "file", count, "bytes", args.out.stat().st_size, "build", build)
    for rel in TARGETS:
        print(" ", rel, len(files[rel]), originals[rel][:12])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
