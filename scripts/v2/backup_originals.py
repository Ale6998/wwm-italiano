"""Salva i 3 file originali v2 del gioco in una cartella di backup con hash e buildid.

Uso: .venv\\Scripts\\python.exe scripts\\v2\\backup_originals.py --out work\\backupNN
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.v2.v2file import backup_name
from wwmit.gamedir import steam_build
from wwmit.install import TARGETS

DEFAULT_GAME = Path(r"C:\Steam\steamapps\common\Where Winds Meet")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=DEFAULT_GAME)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)
    state = {"game_build": steam_build(args.game), "targets": {}}
    for rel in TARGETS:
        src = args.game.joinpath(*rel.split("/"))
        if not src.is_file():
            print(f"Errore: manca {src}", file=sys.stderr)
            return 1
        dst = out / backup_name(rel)
        shutil.copy2(src, dst)
        digest = sha256(src)
        if sha256(dst) != digest:
            print(f"Errore: la copia {dst} non corrisponde all'originale", file=sys.stderr)
            return 1
        state["targets"][rel] = {"sha256": digest, "size": src.stat().st_size, "backup": dst.name}
        print(f"{rel}: {src.stat().st_size} byte  {digest}")
    (out / "state.json").write_text(json.dumps(state, indent=2), encoding="utf-8")
    print("build", state["game_build"], "backup in", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
