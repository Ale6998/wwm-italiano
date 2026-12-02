"""Comandi da terminale: python -m wwmit find | probe | restore."""

import argparse
import hashlib
import sqlite3
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from wwmit.build import BUILT_DIR, BuildError, build, checked_expectations, progress
from wwmit.pack import PackError, load_excluded, write_pack
from wwmit.db import DB_NAME, ExtractError, extract
from wwmit.gamedir import find_game, steam_build
from wwmit.glossary import load as load_glossary
from wwmit.install import InstallError, install, originals, restore
from wwmit.mapfile import FormatError, patch, read_strings
from wwmit.translate import (
    DEFAULT_MODEL,
    MAX_PARALLEL,
    MAX_USAGE_LIMIT,
    ClaudeCli,
    CliError,
    UnreadableReplies,
    UsageGuard,
    UsageLimit,
    USAGE_CHECK_SECONDS,
    UsageUnreadable,
    count_pending,
    format_usage,
    read_usage,
    run,
    usage_guard,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GAME = Path(r"C:\Steam\steamapps\common\Where Winds Meet")
DEFAULT_WORK = PROJECT_ROOT / "work"
DEFAULT_GLOSSARY = PROJECT_ROOT / "data" / "glossary.csv"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _scan(game: Path, work: Path, text: str) -> dict[str, tuple[bytes, list[int]]]:
    """Per ogni originale che contiene `text`: contenuto e id con quel testo esatto."""
    found: dict[str, tuple[bytes, list[int]]] = {}
    for rel, path in originals(game, work).items():
        data = path.read_bytes()
        ids = sorted(ident for ident, value in read_strings(data).items() if value == text)
        if ids:
            found[rel] = (data, ids)
    return found


def _fail(message: str) -> int:
    print(f"Errore: {message}", file=sys.stderr)
    return 1


def _cmd_find(args: argparse.Namespace) -> int:
    found = _scan(args.game, args.work, args.text)
    if not found:
        return _fail(f"testo non trovato nei file del gioco: {args.text}")
    for rel, (_data, ids) in found.items():
        print(f"{rel}: {len(ids)} id: {', '.join(str(ident) for ident in ids)}")
    return 0


def _cmd_probe(args: argparse.Namespace) -> int:
    if not args.new:
        return _fail("la traduzione non può essere vuota")
    found = _scan(args.game, args.work, args.text)
    if not found:
        return _fail(f"testo non trovato nei file del gioco: {args.text}")
    expected: dict[str, str] = {}
    with tempfile.TemporaryDirectory() as scratch:
        # La prova a secco costruisce in una cartella temporanea: non lascia nulla in work/.
        built_root = Path(scratch) if args.dry_run else args.work / "built"
        for rel, (data, ids) in found.items():
            built = patch(data, {ident: args.new for ident in ids})
            target = built_root.joinpath(*rel.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(built)
            expected[rel] = _sha256(data)
            print(f"{rel}: {len(ids)} id modificati")
        install(args.game, args.work, built_root, expected, args.dry_run)
    if args.dry_run:
        print("Prova a secco: nessun file del gioco è stato toccato.")
    else:
        print("Installazione completata.")
    return 0


def _cmd_extract(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    counts = extract(args.game, args.work)
    elapsed = time.perf_counter() - started
    print(
        f"Sorgenti distinte: {counts.total} (nuove: {counts.new}, già tradotte: {counts.known}). "
        f"Tempo: {elapsed:.1f} s"
    )
    return 0


def _print_usage_now(cli: ClaudeCli) -> None:
    """Stampa l'uso attuale dei limiti; una lettura fallita viene segnalata, non ignorata."""
    try:
        print(format_usage(read_usage(cli.usage_report())))
    except (CliError, UsageLimit, UsageUnreadable) as error:
        print(f"Uso non leggibile: {error}")


def _cmd_translate(args: argparse.Namespace) -> int:
    if not 1 <= args.max_usage <= MAX_USAGE_LIMIT:
        return _fail(f"--max-usage deve essere tra 1 e {MAX_USAGE_LIMIT}")
    if not 1 <= args.parallel <= MAX_PARALLEL:
        return _fail(f"--parallel deve essere tra 1 e {MAX_PARALLEL}")
    db_path = args.work / DB_NAME
    if not db_path.exists():
        return _fail(f"manca {db_path}: eseguire prima 'extract'")
    glossary = load_glossary(args.glossary)
    cli = ClaudeCli(args.model)
    guard = usage_guard(
        cli.usage_report,
        args.max_usage,
        on_reading=lambda lines: print(format_usage(lines)),
        every_seconds=USAGE_CHECK_SECONDS,
    )
    started = time.perf_counter()
    status = 0
    conn = sqlite3.connect(db_path, isolation_level=None)
    try:
        counts = run(
            conn, glossary, args.model, cli, args.limit, log=print,
            unreadable_dir=args.work / "unreadable", guard=guard, parallel=args.parallel,
        )
        print(f"Fatto: tradotti {counts.done}, falliti {counts.failed}, ancora da tradurre {counts.remaining}.")
    except UsageGuard as stop:
        remaining = count_pending(conn)
        print(f"Fermato prima della soglia: {stop}. I blocchi già salvati restano; "
              f"ancora da tradurre: {remaining}.")
    except UsageLimit as error:
        print(f"Fermato: {error}. I blocchi già salvati restano; riprova più tardi.")
        status = 2
    except KeyboardInterrupt:
        print("Interrotto: i blocchi già salvati restano nel database.")
        status = 130
    finally:
        conn.close()
        _print_usage_now(cli)
        usage = cli.usage
        print(
            f"Token: entrata {usage.input_tokens}, uscita {usage.output_tokens}, "
            f"lettura cache {usage.cache_read_tokens}, scrittura cache {usage.cache_creation_tokens}. "
            f"Tempo: {time.perf_counter() - started:.1f} s"
        )
    return status


PACK_NAME = "traduzione-it.wwmit"
EXCLUDED_FILE = Path(__file__).resolve().parent / "escluse_hud.txt"  # testi lasciati in inglese, uno per impronta


def _cmd_pack(args: argparse.Namespace) -> int:
    db_path = args.work / DB_NAME
    if not db_path.exists():
        return _fail(f"manca {db_path}: eseguire prima 'extract'")
    out = args.out or args.work / PACK_NAME
    excluded = load_excluded(EXCLUDED_FILE)
    game = find_game()
    build = steam_build(game) if game is not None else None
    count = write_pack(db_path, out, date.today().isoformat(), game_build=build, exclude=excluded)
    print(f"File di traduzione salvato in {out}: {count} testi.")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    db_path = args.work / DB_NAME
    if not db_path.exists():
        return _fail(f"manca {db_path}: eseguire prima 'extract'")
    counts = progress(db_path)
    print(f"Tradotte: {counts.ok}, fallite: {counts.failed}, in attesa: {counts.pending} (testi distinti)")
    return 0


def _cmd_build(args: argparse.Namespace) -> int:
    started = time.perf_counter()
    built = build(args.game, args.work, log=print)
    print(f"Build in {built} completata in {time.perf_counter() - started:.1f} s.")
    return 0


def _cmd_install(args: argparse.Namespace) -> int:
    expected = checked_expectations(args.work)
    install(args.game, args.work, args.work / BUILT_DIR, expected, args.dry_run)
    print("Prova a secco: nessun file del gioco è stato toccato." if args.dry_run else "Installazione completata.")
    return 0


def _cmd_restore(args: argparse.Namespace) -> int:
    left = restore(args.game, args.work)
    print("Ripristino completato: file originali riportati nel gioco.")
    for rel in left:
        print(f"Lasciato invariato (né nostro né originale): {rel}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--game", type=Path, default=DEFAULT_GAME, help="cartella del gioco")
    common.add_argument("--work", type=Path, default=DEFAULT_WORK, help="cartella di lavoro")

    parser = argparse.ArgumentParser(prog="python -m wwmit", description="Traduzione italiana di Where Winds Meet")
    commands = parser.add_subparsers(dest="command", required=True)

    find = commands.add_parser("find", parents=[common], help="trova i file e gli id con un testo esatto")
    find.add_argument("text")
    find.set_defaults(run=_cmd_find)

    probe = commands.add_parser("probe", parents=[common], help="sostituisce un testo in tutti i file del gioco")
    probe.add_argument("text")
    probe.add_argument("new")
    probe.add_argument("--dry-run", action="store_true", help="controlla e costruisce senza installare")
    probe.set_defaults(run=_cmd_probe)

    restore_cmd = commands.add_parser("restore", parents=[common], help="riporta i file originali")
    restore_cmd.set_defaults(run=_cmd_restore)

    extract_cmd = commands.add_parser("extract", parents=[common], help="estrae le frasi nel database di lavoro")
    extract_cmd.set_defaults(run=_cmd_extract)

    pack_cmd = commands.add_parser("pack", parents=[common], help="crea il file di traduzione per il launcher")
    pack_cmd.add_argument("--out", type=Path, default=None, help=f"file da creare (predefinito: work\\{PACK_NAME})")
    pack_cmd.set_defaults(run=_cmd_pack)

    status_cmd = commands.add_parser("status", parents=[common], help="quante traduzioni ok, fallite e in attesa")
    status_cmd.set_defaults(run=_cmd_status)

    build_cmd = commands.add_parser("build", parents=[common], help="costruisce i file tradotti in work/built")
    build_cmd.set_defaults(run=_cmd_build)

    install_cmd = commands.add_parser("install", parents=[common], help="installa work/built nel gioco")
    install_cmd.add_argument("--dry-run", action="store_true", help="controlla senza scrivere nel gioco")
    install_cmd.set_defaults(run=_cmd_install)

    translate_cmd = commands.add_parser("translate", parents=[common], help="traduce con claude -p, a blocchi")
    translate_cmd.add_argument("--limit", type=int, default=None, help="al massimo N testi in questa esecuzione")
    translate_cmd.add_argument("--model", default=DEFAULT_MODEL, help="modello di Claude")
    translate_cmd.add_argument("--glossary", type=Path, default=DEFAULT_GLOSSARY, help="file CSV del glossario")
    translate_cmd.add_argument(
        "--max-usage", type=int, default=MAX_USAGE_LIMIT,
        help=f"si ferma prima che un limite raggiunga N%% (da 1 a {MAX_USAGE_LIMIT})",
    )
    translate_cmd.add_argument(
        "--parallel", type=int, default=1,
        help=f"richieste in volo insieme (da 1 a {MAX_PARALLEL})",
    )
    translate_cmd.set_defaults(run=_cmd_translate)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        return args.run(args)
    except (
        InstallError, FormatError, ExtractError, BuildError, PackError, CliError, UnreadableReplies, sqlite3.Error,
        OSError,
    ) as error:
        return _fail(str(error))


def _make_console_safe(stream) -> None:
    """Scrive in UTF-8 senza fermarsi sui caratteri non rappresentabili."""
    stream.reconfigure(encoding="utf-8", errors="replace")


if __name__ == "__main__":
    for console in (sys.stdout, sys.stderr):
        _make_console_safe(console)
    sys.exit(main())
