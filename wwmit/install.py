"""Installazione reversibile dei file tradotti nel gioco."""

import hashlib
import json
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

# File bersaglio, dal meno al più prioritario.
TARGETS: tuple[str, ...] = (
    "Package/HD/oversea/v2/locale/translate_words_map_en",
    "Package/HD/oversea/v2/locale/translate_words_map_en_diff",
    "LocalData/Patch/HD/oversea/v2/locale/translate_words_map_en_diff",
)
MARGIN = 256 * 1024 * 1024
STATE_ROOM = 1024 * 1024
TMP_SUFFIX = ".wwmit-tmp"


class InstallError(Exception):
    """Installazione o ripristino non sicuri."""


@dataclass(frozen=True)
class _Step:
    rel: str
    game_file: Path
    built_file: Path
    original: str
    output: str
    needs_backup: bool


def _target(root: Path, rel: str) -> Path:
    return root.joinpath(*rel.split("/"))


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _backup_path(work: Path, digest: str) -> Path:
    return work / "backup" / digest


def _temp_next_to(target: Path) -> Path:
    return target.with_name(target.name + TMP_SUFFIX)


def _translate(error: BaseException, message: str) -> BaseException:
    """Le errori di sistema diventano InstallError; le altre restano invariate."""
    if isinstance(error, OSError):
        return InstallError(f"{message}: {error}")
    return error


def _discard(paths: list[Path]) -> None:
    for path in paths:
        path.unlink(missing_ok=True)


def _valid_state(state: object) -> bool:
    """Forma attesa: {"targets": {rel: {"original": testo, "outputs": [testo, ...]}}}."""
    if not isinstance(state, dict) or not isinstance(state.get("targets"), dict):
        return False
    for record in state["targets"].values():
        if not isinstance(record, dict) or not isinstance(record.get("original"), str):
            return False
        outputs = record.get("outputs")
        if not isinstance(outputs, list) or not all(isinstance(output, str) for output in outputs):
            return False
    return True


def _bad_state(path: Path) -> InstallError:
    return InstallError(f"File di stato non valido {path}: verificare i file del gioco con Steam e riprovare")


def load_state(work: Path) -> dict:
    path = work / "state.json"
    if not path.exists():
        return {"targets": {}}
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise InstallError(f"File di stato illeggibile {path}: {error}") from error
    except RecursionError as error:
        raise _bad_state(path) from error
    if not _valid_state(state):
        raise _bad_state(path)
    return state


def _write_state(work: Path, state: dict) -> None:
    path = work / "state.json"
    tmp = path.with_name(path.name + TMP_SUFFIX)
    tmp.unlink(missing_ok=True)
    with tmp.open("x", encoding="utf-8") as handle:
        json.dump(state, handle, indent=2, sort_keys=True)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def _with_outputs(state: dict, steps: list[_Step]) -> dict:
    targets = dict(state["targets"])
    for step in steps:
        record = targets.get(step.rel)
        outputs = [] if record is None or record["original"] != step.original else list(record["outputs"])
        if step.output not in outputs:
            outputs.append(step.output)
        targets[step.rel] = {"original": step.original, "outputs": outputs}
    return {"targets": targets}


def _verified_backup(work: Path, digest: str) -> Path:
    path = _backup_path(work, digest)
    if not path.exists():
        raise InstallError(f"Manca la copia di sicurezza {digest[:12]}")
    if sha256_file(path) != digest:
        raise InstallError(f"La copia di sicurezza {path} è danneggiata")
    return path


def _copy_verified(src: Path, dst: Path, digest: str) -> None:
    """Copia `src` in `dst` creandolo da zero: un percorso già presente (anche un collegamento) viene tolto prima."""
    dst.unlink(missing_ok=True)
    with src.open("rb") as reader, dst.open("xb") as writer:
        shutil.copyfileobj(reader, writer)
        writer.flush()
        os.fsync(writer.fileno())
    if sha256_file(dst) != digest:
        raise InstallError(f"La copia di {src} non corrisponde all'hash atteso")


def _make_backup(work: Path, step: _Step) -> None:
    final = _backup_path(work, step.original)
    tmp = final.with_name(final.name + TMP_SUFFIX)
    try:
        _copy_verified(step.game_file, tmp, step.original)
        os.replace(tmp, final)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _free_bytes(path: Path) -> int:
    return shutil.disk_usage(path).free


def _nearest_existing(path: Path) -> Path:
    current = path
    while not current.exists():
        current = current.parent
    return current


def _drive(path: Path) -> str:
    return os.path.splitdrive(os.path.abspath(path))[0].upper()


def _plan(
    game: Path,
    work: Path,
    built: Path,
    expected: dict[str, str],
    state: dict,
) -> list[_Step]:
    unknown = sorted(set(expected) - set(TARGETS))
    if unknown:
        raise InstallError(f"Bersagli sconosciuti: {', '.join(unknown)}")
    steps = []
    for rel in TARGETS:
        if rel not in expected:
            continue
        game_file = _target(game, rel)
        built_file = _target(built, rel)
        if not game_file.is_file():
            raise InstallError(f"File del gioco mancante: {game_file}")
        if not built_file.is_file():
            raise InstallError(f"File tradotto mancante: {built_file}")
        original = expected[rel]
        current = sha256_file(game_file)
        record = state["targets"].get(rel)
        ours = record is not None and current in record["outputs"]
        if ours and record["original"] != original:
            raise InstallError(f"{rel}: l'originale non corrisponde alla copia di sicurezza registrata")
        if current != original and not ours:
            raise InstallError(
                f"{rel} è cambiato dopo l'estrazione (aggiornamento di Steam?): rifare l'estrazione"
            )
        needs_backup = not _backup_path(work, original).exists()
        if needs_backup and ours:
            raise InstallError(f"Manca la copia di sicurezza di {rel}: installazione rifiutata")
        if not needs_backup:
            _verified_backup(work, original)
        steps.append(_Step(rel, game_file, built_file, original, sha256_file(built_file), needs_backup))
    return steps


def _preflight(work: Path, steps: list[_Step]) -> None:
    """Controlla scrivibilità e spazio libero senza scrivere nulla."""
    if not steps:
        return
    needs: dict[str, int] = {}
    places: dict[str, Path] = {}

    def claim(path: Path, amount: int) -> None:
        key = _drive(path)
        needs[key] = needs.get(key, 0) + amount
        places.setdefault(key, _nearest_existing(path))

    for step in steps:
        if not os.access(step.game_file, os.W_OK):
            raise InstallError(f"Il file del gioco è di sola lettura: {step.game_file}")
        if not os.access(step.game_file.parent, os.W_OK):
            raise InstallError(f"Cartella del gioco non scrivibile: {step.game_file.parent}")
        claim(step.game_file, step.built_file.stat().st_size)
        if step.needs_backup:
            claim(work, step.game_file.stat().st_size)
    claim(work, STATE_ROOM)
    if not os.access(_nearest_existing(work), os.W_OK):
        raise InstallError(f"Cartella di lavoro non scrivibile: {work}")
    for key, need in needs.items():
        free = _free_bytes(places[key])
        if free < need + MARGIN:
            raise InstallError(
                f"Spazio insufficiente su {key}: servono {need + MARGIN} byte, liberi {free}"
            )


def _replace_all(pairs: list[tuple[Path, Path]]) -> None:
    done = 0
    try:
        for tmp, target in pairs:
            os.replace(tmp, target)
            done += 1
    except BaseException:
        _discard([tmp for tmp, _ in pairs[done:]])
        raise


def _apply(game: Path, work: Path, steps: list[_Step], state: dict) -> None:
    staged: list[tuple[Path, Path]] = []
    try:
        (work / "backup").mkdir(parents=True, exist_ok=True)
        for step in steps:
            if step.needs_backup:
                _make_backup(work, step)
        for step in steps:
            tmp = _temp_next_to(step.game_file)
            staged.append((tmp, step.game_file))
            _copy_verified(step.built_file, tmp, step.output)
        _write_state(work, _with_outputs(state, steps))
    except BaseException as error:
        _discard([tmp for tmp, _ in staged])
        raise _translate(error, "Preparazione fallita, il gioco non è stato modificato")
    try:
        _replace_all(staged)
    except BaseException as error:
        restore(game, work)
        raise _translate(error, "Sostituzione fallita, i file sono stati riportati all'originale")


def install(
    game: Path,
    work: Path,
    built: Path,
    expected: dict[str, str],
    dry_run: bool,
) -> None:
    """Installa i file in `built` al posto degli originali indicati in `expected`.

    Con `dry_run` esegue solo i controlli e non scrive nulla.
    """
    state = load_state(work)
    steps = _plan(game, work, built, expected, state)
    _preflight(work, steps)
    if dry_run:
        return
    _apply(game, work, steps, state)


def originals(game: Path, work: Path) -> dict[str, Path]:
    """Restituisce il file originale di ogni bersaglio presente nel gioco."""
    state = load_state(work)
    result: dict[str, Path] = {}
    for rel in TARGETS:
        target = _target(game, rel)
        if not target.is_file():
            continue
        record = state["targets"].get(rel)
        current = sha256_file(target)
        if record is not None and current in record["outputs"] and current != record["original"]:
            result[rel] = _verified_backup(work, record["original"])
        else:
            result[rel] = target
    return result


def restore(game: Path, work: Path) -> list[str]:
    """Riporta all'originale i bersagli che contengono una nostra installazione.

    Restituisce i bersagli lasciati com'erano perché né nostri né originali.
    """
    state = load_state(work)
    left: list[str] = []
    staged: list[tuple[Path, Path]] = []
    try:
        for rel in TARGETS:
            target = _target(game, rel)
            record = state["targets"].get(rel)
            if record is None or not target.is_file():
                continue
            current = sha256_file(target)
            if current == record["original"]:
                continue
            if current not in record["outputs"]:
                left.append(rel)
                continue
            backup = _verified_backup(work, record["original"])
            tmp = _temp_next_to(target)
            staged.append((tmp, target))
            _copy_verified(backup, tmp, record["original"])
    except BaseException as error:
        _discard([tmp for tmp, _ in staged])
        raise _translate(error, "Ripristino fallito, il gioco non è stato modificato")
    try:
        _replace_all(staged)
    except BaseException as error:
        raise _translate(error, "Ripristino fallito durante la sostituzione")
    return left
