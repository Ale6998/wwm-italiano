"""Costruzione dei file tradotti in work/built, pronti per l'installazione."""

import hashlib
import json
import shutil
import sqlite3
from collections.abc import Callable, Mapping
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from wwmit.db import DB_NAME, original_hashes
from wwmit.install import TARGETS, originals
from wwmit.mapfile import patch

BUILT_DIR = "built"
MANIFEST = "manifest.json"  # originali usati e numero di traduzioni ok: una build superata non si installa
STAGING = "built.new"


class BuildError(Exception):
    """Build o installazione non valide: nulla è stato scritto nel gioco."""


@dataclass(frozen=True)
class Progress:
    ok: int
    failed: int
    pending: int


def _connect_read_only(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(Path(db_path).resolve().as_uri() + "?mode=ro", uri=True)


def _require_db(work: Path) -> Path:
    db_path = work / DB_NAME
    if not db_path.exists():
        raise BuildError(f"manca {db_path}: eseguire prima 'extract'")
    return db_path


def _count_ok(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT COUNT(*) FROM translations WHERE status = 'ok'").fetchone()[0]


def progress(db_path: Path) -> Progress:
    """Traduzioni ok e fallite, e testi distinti ancora in attesa."""
    with closing(_connect_read_only(db_path)) as conn:
        ok = _count_ok(conn)
        failed = conn.execute("SELECT COUNT(*) FROM translations WHERE status = 'failed'").fetchone()[0]
        pending = conn.execute(
            "SELECT COUNT(DISTINCT source) FROM lines WHERE source NOT IN (SELECT source FROM translations)"
        ).fetchone()[0]
    return Progress(ok=ok, failed=failed, pending=pending)


def _replacements(conn: sqlite3.Connection) -> dict[str, dict[int, str]]:
    """File -> id -> traduzione, solo per le righe la cui frase ha una traduzione ok."""
    rows = conn.execute(
        "SELECT l.file, l.id, t.italian FROM lines AS l "
        "JOIN translations AS t ON t.source = l.source WHERE t.status = 'ok'"
    ).fetchall()
    result: dict[str, dict[int, str]] = {}
    for file, ident, italian in rows:
        result.setdefault(file, {})[int(ident)] = italian
    return result


def _originals_for(game: Path, work: Path, expected: dict[str, str]) -> dict[str, bytes]:
    """Legge gli originali attesi, verificandone l'hash con quello dell'ultima estrazione."""
    found = originals(game, work)
    unexpected = sorted(set(found) - set(expected))
    if unexpected:
        raise BuildError(f"file non presenti nell'ultima estrazione: {', '.join(unexpected)}: rifare l'estrazione")
    contents: dict[str, bytes] = {}
    for rel in TARGETS:
        if rel not in expected:
            continue
        if rel not in found:
            raise BuildError(f"manca il file originale {rel}: rifare l'estrazione")
        data = found[rel].read_bytes()
        if hashlib.sha256(data).hexdigest() != expected[rel]:
            raise BuildError(f"{rel} è cambiato dall'ultima estrazione: rifare l'estrazione")
        contents[rel] = data
    return contents


def write_built(base: Path, files: Mapping[str, bytes], manifest: str | None = None) -> Path:
    """Scrive `files` (percorso relativo -> contenuto) in base/built.

    Prima scrive in una cartella di prova; la build precedente viene sostituita solo a scrittura finita,
    così un errore a metà non lascia file costruiti a metà.
    """
    built = base / BUILT_DIR
    staging = base / STAGING
    if staging.exists():
        shutil.rmtree(staging)
    try:
        staging.mkdir(parents=True)
        for rel, data in files.items():
            target = staging.joinpath(*rel.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        if manifest is not None:
            (staging / MANIFEST).write_text(manifest, encoding="utf-8")
        if built.exists():
            shutil.rmtree(built)
        staging.rename(built)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return built


def build(game: Path, work: Path, log: Callable[[str], None] = lambda message: None) -> Path:
    """Scrive in work/built gli originali con le traduzioni ok; la build precedente viene sostituita solo a fine.

    Gli originali vengono da `originals`, mai dal gioco già tradotto; l'hash deve corrispondere all'ultima estrazione.
    """
    db_path = _require_db(work)
    expected = original_hashes(db_path)
    contents = _originals_for(game, work, expected)
    with closing(_connect_read_only(db_path)) as conn:
        replacements = _replacements(conn)
        ok_count = _count_ok(conn)
    patched: dict[str, bytes] = {}
    for rel, data in contents.items():
        replaced = replacements.get(rel, {})
        patched[rel] = patch(data, replaced)
        log(f"{rel}: {len(replaced)} id sostituiti")
    manifest = json.dumps({"originals": expected, "ok_translations": ok_count}, indent=2, sort_keys=True)
    return write_built(work, patched, manifest)


def checked_expectations(work: Path) -> dict[str, str]:
    """Hash degli originali da installare, dopo aver verificato che la build sia ancora valida."""
    manifest_path = work / BUILT_DIR / MANIFEST
    if not manifest_path.exists():
        raise BuildError("manca la build: eseguire prima 'build'")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise BuildError("il manifest della build è illeggibile: eseguire di nuovo 'build'") from error
    db_path = _require_db(work)
    current = original_hashes(db_path)
    with closing(_connect_read_only(db_path)) as conn:
        ok_count = _count_ok(conn)
    if manifest.get("originals") != current or manifest.get("ok_translations") != ok_count:
        raise BuildError("la build non corrisponde all'ultima estrazione o alle traduzioni: eseguire di nuovo 'build'")
    return current
