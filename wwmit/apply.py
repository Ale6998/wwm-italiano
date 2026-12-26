"""Installazione della traduzione dal file di traduzione: non serve il database di lavoro."""

import hashlib
import os
import time
from dataclasses import dataclass
from enum import Enum
from pathlib import Path

from wwmit.build import BUILT_DIR, write_built
from wwmit.db import effective_texts, translatable
from wwmit.install import TARGETS, install, load_state, originals, sha256_file
from wwmit.mapfile import patch, read_strings
from wwmit.pack import Pack, source_key

MIN_KNOWN = 0.5  # quota minima dei testi traducibili di ogni singolo originale che deve essere nel file
# Bersaglio che il gioco riporta all'originale a ogni avvio: se è originale non è né nostro né di altri.
GAME_RESETS_TARGET = "LocalData/Patch/HD/oversea/v2/locale/translate_words_map_en_diff"


class ApplyError(Exception):
    """Installazione dal file di traduzione non possibile: nulla è stato scritto."""


class GameState(Enum):
    NOT_FOUND = "gioco non trovato"
    NOT_INSTALLED = "non installata"
    INSTALLED = "installata"
    UPDATED = "gioco aggiornato: reinstalla"


@dataclass(frozen=True)
class Result:
    italian: int
    english: int


@dataclass(frozen=True)
class _Plan:
    contents: dict[str, bytes]  # originali letti, per bersaglio
    replacements: dict[str, dict[int, str]]  # id -> traduzione, per bersaglio
    coverage: dict[str, tuple[int, int]]  # bersaglio -> (testi noti, testi traducibili)
    italian: int
    english: int


def _plan(game: Path, data: Path, pack: Pack) -> _Plan:
    """Legge gli originali e conta le traduzioni disponibili; non scrive nulla."""
    found = originals(game, data)
    contents = {rel: found[rel].read_bytes() for rel in TARGETS if rel in found}
    strings = {rel: read_strings(content) for rel, content in contents.items()}
    effective = effective_texts(strings)
    replacements: dict[str, dict[int, str]] = {}
    coverage: dict[str, tuple[int, int]] = {}
    for rel in contents:
        ids = [ident for ident in strings[rel] if translatable(effective[ident])]
        known: dict[int, str] = {}
        for ident in ids:
            key = source_key(effective[ident])
            if key in pack.entries:
                known[ident] = pack.entries[key]
        replacements[rel] = known
        coverage[rel] = (len(known), len(ids))
    texts = {effective[ident] for rel in strings for ident in strings[rel] if translatable(effective[ident])}
    italian = sum(1 for text in texts if source_key(text) in pack.entries)
    return _Plan(contents, replacements, coverage, italian, len(texts) - italian)


def _check_coverage(plan: _Plan) -> None:
    """Ogni originale deve avere abbastanza testi noti: altrimenti la cartella dati è persa o i file non sono quelli giusti."""
    for rel, (known, total) in plan.coverage.items():
        if total and known < MIN_KNOWN * total:
            percent = 100 * known // total
            raise ApplyError(
                f"nel file {Path(rel).name} solo il {percent}% dei testi corrisponde alla traduzione: "
                "verificare i file del gioco con Steam e riprovare"
            )


def _apply_file_pack(game: Path, data: Path, pack: Pack) -> Result:
    """Installa un pack v2 con i file già pronti, dopo aver controllato gli originali attesi."""
    files = pack.files or {}
    original_hashes = pack.original_hashes or {}
    if not files or set(files) - set(TARGETS) or set(files) != set(original_hashes):
        raise ApplyError("file di traduzione non valido: ricreare il pacchetto")
    state = load_state(data)["targets"]
    expected: dict[str, str] = {}
    contents: dict[str, bytes] = {}
    for rel in TARGETS:
        if rel not in files:
            continue
        target = game.joinpath(*rel.split("/"))
        if not target.is_file():
            raise ApplyError(f"File del gioco mancante: {target}")
        original = original_hashes[rel]
        current = sha256_file(target)
        record = state.get(rel)
        ours = record is not None and current in record["outputs"]
        if ours and record["original"] != original:
            raise ApplyError(
                f"{Path(rel).name}: il file installato è di una versione diversa della traduzione: rifare l'installazione"
            )
        if current != original and not ours:
            raise ApplyError(
                f"{Path(rel).name} è cambiato dopo la creazione della traduzione (aggiornamento di Steam?): "
                "serve una traduzione aggiornata"
            )
        expected[rel] = original
        contents[rel] = files[rel]
    data.mkdir(parents=True, exist_ok=True)
    write_built(data, contents)
    install(game, data, data / BUILT_DIR, expected, False)
    return Result(italian=0, english=0)


def keep_reset_target_patched(
    game: Path,
    pack: Pack,
    timeout: float = 120.0,
    interval: float = 0.02,
    stop_event=None,
) -> None:
    """Tiene applicata la traduzione del file LocalData che il gioco riscarica all'avvio.

    Appena il gioco riporta il file all'originale atteso, lo sostituisce di nuovo con quello tradotto.
    Un contenuto diverso (es. gioco aggiornato) non viene toccato.
    """
    if not pack.files or not pack.original_hashes:
        return
    rel = GAME_RESETS_TARGET
    patched = pack.files.get(rel)
    original = pack.original_hashes.get(rel)
    if patched is None or not original:
        return
    target = game.joinpath(*rel.split("/"))
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stop_event is not None and stop_event.is_set():
            return
        try:
            if target.is_file() and target.stat().st_size != len(patched):
                if sha256_file(target) == original:
                    tmp = target.with_name(target.name + ".wwmit-watch-tmp")
                    tmp.write_bytes(patched)
                    os.replace(tmp, target)
        except OSError:
            pass
        time.sleep(interval)


def apply_pack(game: Path, data: Path, pack: Pack) -> Result:
    """Sostituisce nel gioco i testi noti; gli altri restano in inglese.

    Prima di qualsiasi scrittura controlla ogni originale con la soglia MIN_KNOWN.
    """
    if pack.files is not None:
        return _apply_file_pack(game, data, pack)
    plan = _plan(game, data, pack)
    _check_coverage(plan)
    expected = {rel: hashlib.sha256(content).hexdigest() for rel, content in plan.contents.items()}
    data.mkdir(parents=True, exist_ok=True)
    write_built(data, {rel: patch(content, plan.replacements[rel]) for rel, content in plan.contents.items()})
    install(game, data, data / BUILT_DIR, expected, False)
    return Result(italian=plan.italian, english=plan.english)


def game_state(game: Path, data: Path) -> GameState:
    """Stato del gioco rispetto alla traduzione installata, dalla registrazione in `data`."""
    present = [rel for rel in TARGETS if game.joinpath(*rel.split("/")).is_file()]
    if not present:
        return GameState.NOT_FOUND
    recorded = load_state(data)["targets"]
    ours = others = 0
    changed = False
    for rel in present:
        current = sha256_file(game.joinpath(*rel.split("/")))
        record = recorded.get(rel)
        if record is not None and current == record["original"] and (
            current in record["outputs"] or rel == GAME_RESETS_TARGET
        ):
            continue  # neutro: bersaglio senza traduzioni, o riportato dal gioco all'originale
        if rel == GAME_RESETS_TARGET:
            # Il gioco riscrive questo file da solo: se non è il nostro output non conta come
            # "gioco aggiornato"; lo stato dipende dagli altri file della patch.
            if record is not None and current in record["outputs"] and current != record["original"]:
                ours += 1
            continue
        if record is not None and current in record["outputs"]:
            ours += 1
        elif record is not None and current != record["original"]:
            changed = True
        else:
            others += 1
    if changed:
        return GameState.UPDATED
    if ours and not others:
        return GameState.INSTALLED
    if ours:
        return GameState.UPDATED
    return GameState.NOT_INSTALLED
