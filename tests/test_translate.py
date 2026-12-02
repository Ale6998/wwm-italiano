import contextlib
import json
import os
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from wwmit import translate
from wwmit.db import SCHEMA
from wwmit.translate import (
    BATCH_CHARS,
    CliError,
    ClaudeCli,
    Counts,
    SYSTEM_PROMPT,
    Usage,
    UnreadableReplies,
    UsageGuard,
    UsageLimit,
    UsageUnreadable,
    build_command,
    build_env,
    parse_reply,
    parse_usage,
    run,
    usage_guard,
)

SESSION_LOW = "Current session: 32% used · resets Nov 29, 3:40pm (Europe/Rome)"
WEEK_LOW = "Current week (all models): 21% used · resets Dec 2, 1am (Europe/Rome)"
WEEK_96 = "Current week (all models): 96% used · resets Dec 2, 1am (Europe/Rome)"
USAGE_LOW = SESSION_LOW + "\n" + WEEK_LOW + "\n"
USAGE_96 = SESSION_LOW + "\n" + WEEK_96 + "\n"


class FakeReadings:
    """Sostituisce la lettura di /usage: una lettura per chiamata, l'ultima si ripete."""

    def __init__(self, readings: list[str]) -> None:
        self.readings = list(readings)
        self.calls = 0

    def __call__(self) -> str:
        self.calls += 1
        return self.readings[min(self.calls - 1, len(self.readings) - 1)]


def make_db(sources: list[str]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", isolation_level=None)
    for statement in SCHEMA:
        conn.execute(statement)
    for index, source in enumerate(sources, 1):
        conn.execute("INSERT INTO lines VALUES ('F', ?, ?)", (str(index), source))
    return conn


def translations(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
    return conn.execute("SELECT source, italian, status FROM translations ORDER BY source").fetchall()


class FakeCall:
    """Sostituisce il comando claude: restituisce risposte scritte a mano, una per chiamata."""

    def __init__(self, replies: list) -> None:
        self.replies = list(replies)
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class ParseReplyTest(unittest.TestCase):
    def test_tolerates_fence_and_prose(self) -> None:
        text = 'Ecco la traduzione:\n```json\n{"1": "Ciao"}\n```\nBuon lavoro.'
        self.assertEqual(parse_reply(text, {1}), {1: "Ciao"})

    def test_keeps_only_expected_string_values(self) -> None:
        self.assertEqual(parse_reply('{"1": 5, "2": "due", "7": "fuori"}', {1, 2}), {2: "due"})

    def test_non_json_is_empty(self) -> None:
        self.assertEqual(parse_reply("nessun JSON qui", {1}), {})


class RunTest(unittest.TestCase):
    def test_missing_and_invented_ids_are_ignored(self) -> None:
        conn = make_db(["Hello there friend", "Good morning sir"])
        call = FakeCall(['{"1": "Ciao amico caro", "3": "fuori"}', '{"2": "Buongiorno signore"}'])
        counts = run(conn, {}, "m", call, None)
        self.assertEqual(counts, Counts(done=2, failed=0, remaining=0))
        self.assertEqual(
            translations(conn),
            [("Good morning sir", "Buongiorno signore", "ok"), ("Hello there friend", "Ciao amico caro", "ok")],
        )
        self.assertIn("Good morning sir", call.prompts[1])
        self.assertNotIn("Hello there friend", call.prompts[1])

    def test_non_json_reply_saves_nothing(self) -> None:
        conn = make_db(["Hello there friend"])
        call = FakeCall(["Mi dispiace, non posso.", "Ancora testo senza JSON."])
        counts = run(conn, {}, "m", call, None)
        self.assertEqual(counts, Counts(done=0, failed=0, remaining=1))
        self.assertEqual(len(call.prompts), 2)
        self.assertEqual(translations(conn), [])

    def test_unreadable_first_reply_is_retried_once(self) -> None:
        conn = make_db(["Hello there friend"])
        call = FakeCall(["non JSON", '{"1": "Ciao amico caro"}'])
        self.assertEqual(run(conn, {}, "m", call, None), Counts(done=1, failed=0, remaining=0))
        self.assertEqual(call.prompts[0], call.prompts[1])
        self.assertEqual(translations(conn), [("Hello there friend", "Ciao amico caro", "ok")])

    def test_unreadable_reply_is_written_to_directory(self) -> None:
        conn = make_db(["Hello there friend"])
        call = FakeCall(["risposta sbagliata uno", "risposta sbagliata due"])
        with tempfile.TemporaryDirectory() as tmp:
            run(conn, {}, "m", call, None, unreadable_dir=Path(tmp) / "unreadable")
            files = list((Path(tmp) / "unreadable").glob("*-0001.txt"))
            self.assertEqual(len(files), 1)
            content = files[0].read_text(encoding="utf-8")
        self.assertIn("risposta sbagliata uno", content)
        self.assertIn("risposta sbagliata due", content)

    def test_proper_name_identical_is_accepted_after_retry(self) -> None:
        conn = make_db(["Xue Yin Qing"])
        call = FakeCall(['{"1": "Xue Yin Qing"}', '{"1": "Xue Yin Qing"}'])
        self.assertEqual(run(conn, {}, "m", call, None), Counts(done=1, failed=0, remaining=0))
        self.assertEqual(len(call.prompts), 2)
        self.assertEqual(translations(conn), [("Xue Yin Qing", "Xue Yin Qing", "ok")])

    def test_identical_sentence_still_failed(self) -> None:
        conn = make_db(["Press the button now"])
        call = FakeCall(['{"1": "Press the button now"}', '{"1": "Press the button now"}'])
        self.assertEqual(run(conn, {}, "m", call, None), Counts(done=0, failed=1, remaining=0))
        self.assertEqual(translations(conn), [("Press the button now", "Press the button now", "failed")])

    def test_failed_line_retried_once_then_marked_failed(self) -> None:
        conn = make_db(["Cost {0} gold"])
        call = FakeCall(['{"1": "Costo oro"}', '{"1": "Costo oro ancora"}'])
        counts = run(conn, {}, "m", call, None)
        self.assertEqual(counts, Counts(done=0, failed=1, remaining=0))
        self.assertEqual(len(call.prompts), 2)
        self.assertEqual(translations(conn), [("Cost {0} gold", "Costo oro ancora", "failed")])

    def test_length_only_is_accepted_after_retry(self) -> None:
        conn = make_db(["Ok"])
        call = FakeCall(['{"1": "Questo è un testo molto lungo"}', '{"1": "Va bene"}'])
        self.assertEqual(run(conn, {}, "m", call, None), Counts(done=1, failed=0, remaining=0))
        self.assertEqual(translations(conn), [("Ok", "Va bene", "ok")])

    def test_usage_limit_keeps_saved_batches(self) -> None:
        conn = make_db(["Hello there friend " * 200, "Good morning sir " * 230])
        first = "Ciao amico caro " * 200
        call = FakeCall([json.dumps({"1": first}), UsageLimit("limite raggiunto")])
        with self.assertRaises(UsageLimit):
            run(conn, {}, "m", call, None)
        self.assertEqual([row[2] for row in translations(conn)], ["ok"])
        self.assertEqual(len(translations(conn)), 1)

    def test_rerun_skips_translated(self) -> None:
        conn = make_db(["Hello there friend"])
        run(conn, {}, "m", FakeCall(['{"1": "Ciao amico caro"}']), None)
        second = FakeCall([])
        self.assertEqual(run(conn, {}, "m", second, None), Counts(done=0, failed=0, remaining=0))
        self.assertEqual(second.prompts, [])

    def test_batches_respect_size_limit(self) -> None:
        sources = ["Hello there friend " * 180, "Good morning sir " * 200, "Dear old friend " * 440]
        conn = make_db(sources)
        replies = [json.dumps({"1": source.upper()}) for source in sources]
        call = FakeCall(replies)
        self.assertEqual(run(conn, {}, "m", call, None), Counts(done=3, failed=0, remaining=0))
        self.assertEqual(len(call.prompts), 3)
        self.assertGreater(len(sources[2]), BATCH_CHARS)

    def test_three_unreadable_replies_stop_the_run(self) -> None:
        conn = make_db(["Hello there friend " * 200, "Good morning sir " * 230, "Dear old friend " * 440])
        call = FakeCall(["x", "y", "z", "x", "y", "z"])
        with self.assertRaises(UnreadableReplies):
            run(conn, {}, "m", call, None)
        self.assertEqual(len(call.prompts), 6)
        self.assertEqual(translations(conn), [])

    def test_cli_error_is_not_marked_failed(self) -> None:
        conn = make_db(["Hello there friend"])
        with self.assertRaises(CliError):
            run(conn, {}, "m", FakeCall([CliError("boom")]), None)
        self.assertEqual(translations(conn), [])

    def test_limit_caps_number_of_sources(self) -> None:
        conn = make_db(["Hello there friend", "Good morning sir", "Dear old friend"])
        call = FakeCall(['{"1": "Ciao amico caro", "2": "Buongiorno signore"}'])
        self.assertEqual(run(conn, {}, "m", call, 2), Counts(done=2, failed=0, remaining=1))

    def test_keep_term_is_in_prompt_and_enforced(self) -> None:
        conn = make_db(["Go to Kaifeng now"])
        call = FakeCall(['{"1": "Vai a Pechino ora"}', '{"1": "Vai a Kaifeng ora"}'])
        counts = run(conn, {"Kaifeng": ""}, "m", call, None)
        self.assertEqual(counts, Counts(done=1, failed=0, remaining=0))
        self.assertIn("Kaifeng", call.prompts[0])
        self.assertEqual(translations(conn), [("Go to Kaifeng now", "Vai a Kaifeng ora", "ok")])


class UsageParseTest(unittest.TestCase):
    def test_parse_usage_reads_session_and_week(self) -> None:
        self.assertEqual(parse_usage(USAGE_LOW), {"session": 32.0, "week (all models)": 21.0})

    def test_parse_usage_accepts_extra_model_line_with_decimals(self) -> None:
        text = USAGE_LOW + "Current week (Sonnet): 40.5% used · resets Dec 2, 1am (Europe/Rome)\n"
        self.assertEqual(parse_usage(text)["week (Sonnet)"], 40.5)

    def test_missing_week_is_unreadable(self) -> None:
        with self.assertRaises(UsageUnreadable):
            parse_usage(SESSION_LOW + "\n")

    def test_missing_session_is_unreadable(self) -> None:
        with self.assertRaises(UsageUnreadable):
            parse_usage(WEEK_LOW + "\n")

    def test_garbage_is_unreadable(self) -> None:
        with self.assertRaises(UsageUnreadable):
            parse_usage("nessun dato di utilizzo")


class UsageGuardRunTest(unittest.TestCase):
    def test_guard_stops_before_first_request_at_96(self) -> None:
        conn = make_db(["Hello there friend"])
        call = FakeCall([])
        guard = usage_guard(FakeReadings([USAGE_96]), 96)
        with self.assertRaisesRegex(UsageGuard, "week \\(all models\\).*96%"):
            run(conn, {}, "m", call, None, guard=guard)
        self.assertEqual(call.prompts, [])
        self.assertEqual(translations(conn), [])

    def test_guard_stops_between_batches_keeping_saved_rows(self) -> None:
        conn = make_db(["Hello there friend " * 200, "Good morning sir " * 230])
        call = FakeCall([json.dumps({"1": "Ciao amico caro " * 200})])
        guard = usage_guard(FakeReadings([USAGE_LOW, USAGE_96]), 96)
        with self.assertRaises(UsageGuard):
            run(conn, {}, "m", call, None, guard=guard)
        self.assertEqual(len(call.prompts), 1)
        self.assertEqual([row[0] for row in translations(conn)], ["Hello there friend " * 200])

    def test_guard_trips_before_retry_saves_first_pass_rows(self) -> None:
        conn = make_db(["Hello there friend", "Cost {0} gold"])
        call = FakeCall(['{"1": "Ciao amico caro", "2": "Costo oro"}'])
        guard = usage_guard(FakeReadings([USAGE_LOW, USAGE_96]), 96)
        with self.assertRaises(UsageGuard):
            run(conn, {}, "m", call, None, guard=guard)
        self.assertEqual(len(call.prompts), 1)
        self.assertEqual(translations(conn), [("Hello there friend", "Ciao amico caro", "ok")])

    def test_guard_before_unreadable_reask_saves_nothing(self) -> None:
        conn = make_db(["Hello there friend"])
        call = FakeCall(["non JSON"])
        guard = usage_guard(FakeReadings([USAGE_LOW, USAGE_96]), 96)
        with self.assertRaises(UsageGuard):
            run(conn, {}, "m", call, None, guard=guard)
        self.assertEqual(len(call.prompts), 1)
        self.assertEqual(translations(conn), [])

    def test_unreadable_usage_stops(self) -> None:
        conn = make_db(["Hello there friend"])
        call = FakeCall([])
        guard = usage_guard(FakeReadings(["nessun dato"]), 96)
        with self.assertRaisesRegex(UsageGuard, "non leggibile"):
            run(conn, {}, "m", call, None, guard=guard)
        self.assertEqual(call.prompts, [])

    def test_usage_read_failure_fails_closed(self) -> None:
        conn = make_db(["Hello there friend"])
        call = FakeCall([])

        def broken() -> str:
            raise CliError("boom")

        with self.assertRaises(UsageGuard):
            run(conn, {}, "m", call, None, guard=usage_guard(broken, 96))
        self.assertEqual(call.prompts, [])

    def test_guard_is_a_usage_limit(self) -> None:
        self.assertTrue(issubclass(UsageGuard, UsageLimit))


class FakeClock:
    """Orologio finto: il tempo passa solo quando il test lo sposta."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class UsageGuardIntervalTest(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = FakeClock()

    def test_skips_reading_within_interval(self) -> None:
        readings = FakeReadings([USAGE_LOW])
        check = usage_guard(readings, 96, every_seconds=300, clock=self.clock)
        check()
        self.clock.now = 299
        check()
        self.assertEqual(readings.calls, 1)

    def test_reads_again_after_interval(self) -> None:
        readings = FakeReadings([USAGE_LOW])
        check = usage_guard(readings, 96, every_seconds=300, clock=self.clock)
        check()
        self.clock.now = 300
        check()
        self.assertEqual(readings.calls, 2)

    def test_near_threshold_reads_every_request(self) -> None:
        near_week = "Current week (all models): 91% used · resets Dec 2, 1am (Europe/Rome)"
        readings = FakeReadings([SESSION_LOW + "\n" + near_week + "\n"])
        check = usage_guard(readings, 96, every_seconds=300, clock=self.clock)
        check()
        check()
        check()
        self.assertEqual(readings.calls, 3)

    def test_failed_reading_is_repeated_at_once(self) -> None:
        readings = FakeReadings(["nessun dato", USAGE_LOW])
        check = usage_guard(readings, 96, every_seconds=300, clock=self.clock)
        with self.assertRaises(UsageGuard):
            check()
        check()
        self.assertEqual(readings.calls, 2)

    def test_over_threshold_reading_is_repeated_at_once(self) -> None:
        readings = FakeReadings([USAGE_96, USAGE_LOW])
        check = usage_guard(readings, 96, every_seconds=300, clock=self.clock)
        with self.assertRaises(UsageGuard):
            check()
        check()
        self.assertEqual(readings.calls, 2)


def echo(prompt: str) -> str:
    """Traduzione finta in maiuscolo, letta dal JSON della richiesta (funziona anche tra più thread)."""
    lines = json.loads(prompt.split("lines: ", 1)[1])
    return json.dumps({key: text.upper() for key, text in lines.items()})


def first_text(prompt: str) -> str:
    return next(iter(json.loads(prompt.split("lines: ", 1)[1]).values()))


class ParallelRunTest(unittest.TestCase):
    def setUp(self) -> None:
        # Ogni testo supera metà del limite del blocco: un blocco per testo.
        self.sources = [f"Hello {index} there friend " * 170 for index in range(5)]

    def test_two_requests_are_in_flight_together(self) -> None:
        conn = make_db(self.sources[:4])
        barrier = threading.Barrier(2, timeout=5)
        lock = threading.Lock()
        active = peak = 0

        def call(prompt: str) -> str:
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                barrier.wait()  # passa solo se due richieste sono davvero in volo insieme
            finally:
                with lock:
                    active -= 1
            return echo(prompt)

        self.assertEqual(run(conn, {}, "m", call, None, parallel=2), Counts(done=4, failed=0, remaining=0))
        self.assertEqual(peak, 2)

    def test_never_more_than_parallel_in_flight(self) -> None:
        conn = make_db(self.sources)
        lock = threading.Lock()
        active = peak = 0

        def call(prompt: str) -> str:
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            with lock:
                active -= 1
            return echo(prompt)

        self.assertEqual(run(conn, {}, "m", call, None, parallel=2).done, 5)
        self.assertLessEqual(peak, 2)

    def test_every_text_is_saved_once(self) -> None:
        conn = make_db(self.sources[:4])
        self.assertEqual(run(conn, {}, "m", echo, None, parallel=2).done, 4)
        rows = conn.execute("SELECT source, COUNT(*) FROM translations GROUP BY source").fetchall()
        self.assertEqual(sorted(count for _source, count in rows), [1, 1, 1, 1])

    def test_usage_limit_saves_inflight_rows_and_starts_nothing_new(self) -> None:
        conn = make_db(self.sources[:3])
        second_started = threading.Event()
        a_raised = threading.Event()
        lock = threading.Lock()
        started: list[str] = []

        def call(prompt: str) -> str:
            text = first_text(prompt)
            with lock:
                started.append(text[:8])
            if text.startswith("Hello 0"):
                second_started.wait(5)  # il secondo blocco deve essere già in volo quando questo fallisce
                a_raised.set()
                raise UsageLimit("limite d'uso di Claude raggiunto")
            if text.startswith("Hello 1"):
                second_started.set()
                a_raised.wait(5)  # resta in volo finché il primo blocco non ha sollevato l'eccezione
            return echo(prompt)

        with self.assertRaises(UsageLimit):
            run(conn, {}, "m", call, None, parallel=2)
        self.assertEqual(
            [row[0] for row in conn.execute("SELECT source FROM translations")],
            [self.sources[1]],
        )
        self.assertIn("Hello 1 ", started)
        self.assertNotIn("Hello 2 ", started)

    def test_keyboard_interrupt_starts_nothing_new(self) -> None:
        conn = make_db(self.sources[:4])
        release = threading.Event()
        calls: list[str] = []

        def call(prompt: str) -> str:
            calls.append(prompt)
            release.wait(5)
            return echo(prompt)

        def interrupt(*args, **kwargs):
            release.set()
            raise KeyboardInterrupt

        with mock.patch.object(translate, "wait", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                run(conn, {}, "m", call, None, parallel=2)
        self.assertEqual(len(calls), 2)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM translations").fetchone()[0], 2)

    def test_parallel_out_of_range_is_refused(self) -> None:
        conn = make_db(self.sources[:1])
        with self.assertRaises(ValueError):
            run(conn, {}, "m", echo, None, parallel=4)


class CommandTest(unittest.TestCase):
    def test_usage_report_command_and_environment(self) -> None:
        stdout = json.dumps({"type": "result", "result": USAGE_LOW, "num_turns": 0})
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout.encode("utf-8"), stderr=b"")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "secret", "PATH": "C:/Windows"}, clear=True):
            with mock.patch.object(translate.subprocess, "run", return_value=completed) as run_mock:
                text = ClaudeCli("m", executable="C:/bin/claude.exe").usage_report()
        self.assertEqual(text, USAGE_LOW)
        self.assertEqual(
            run_mock.call_args.args[0],
            ["C:/bin/claude.exe", "-p", "/usage", "--output-format", "json",
             "--safe-mode", "--strict-mcp-config", "--no-session-persistence"],
        )
        kwargs = run_mock.call_args.kwargs
        self.assertNotIn("shell", kwargs)
        self.assertNotIn("ANTHROPIC_API_KEY", kwargs["env"])
        self.assertIsNotNone(kwargs["cwd"])

    def test_command_and_environment(self) -> None:
        command = build_command("C:/bin/claude.exe", "claude-haiku-5-5")
        self.assertEqual(command[0], "C:/bin/claude.exe")
        self.assertEqual(
            command[1:],
            [
                "-p", "--model", "claude-haiku-5-5", "--effort", "high", "--output-format", "json",
                "--safe-mode", "--strict-mcp-config", "--tools", "", "--no-session-persistence",
                "--system-prompt", SYSTEM_PROMPT,
            ],
        )
        self.assertNotIn("--bare", command)

    def test_api_key_removed_from_env(self) -> None:
        environ = {
            "PATH": "C:/Windows", "USERPROFILE": "C:/Users/utente", "APPDATA": "C:/Users/utente/AppData/Roaming",
            "ANTHROPIC_API_KEY": "k1", "ANTHROPIC_AUTH_TOKEN": "t1", "ANTHROPIC_BASE_URL": "https://x",
            "CLAUDECODE": "1", "CLAUDE_CODE_ENTRYPOINT": "cli", "claude_session": "s",
        }
        self.assertEqual(
            build_env(environ),
            {"PATH": "C:/Windows", "USERPROFILE": "C:/Users/utente", "APPDATA": "C:/Users/utente/AppData/Roaming"},
        )

    def test_call_runs_without_shell_with_utf8_stdin_and_clean_env(self) -> None:
        stdout = json.dumps({"is_error": False, "result": '{"1": "Ciao"}', "usage": {"input_tokens": 7}})
        completed = subprocess.CompletedProcess(args=[], returncode=0, stdout=stdout.encode("utf-8"), stderr=b"")
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "secret", "PATH": "C:/Windows"}, clear=True):
            with mock.patch.object(translate.subprocess, "run", return_value=completed) as run_mock:
                cli = ClaudeCli("claude-haiku-5-5", executable="C:/bin/claude.exe")
                reply = cli("Traduci: caffè é")
        self.assertEqual(reply, '{"1": "Ciao"}')
        self.assertEqual(cli.usage.input_tokens, 7)
        kwargs = run_mock.call_args.kwargs
        self.assertNotIn("shell", kwargs)
        self.assertEqual(kwargs["input"], "Traduci: caffè é".encode("utf-8"))
        self.assertNotIn("ANTHROPIC_API_KEY", kwargs["env"])
        self.assertEqual(kwargs["env"]["PATH"], "C:/Windows")
        self.assertIsNotNone(kwargs["cwd"])
        self.assertIsNotNone(kwargs["timeout"])

    def test_cmd_shim_is_refused(self) -> None:
        with self.assertRaisesRegex(CliError, "eseguibile"):
            ClaudeCli("m", executable="C:/npm/claude.cmd")

    def test_usage_limit_message_raises_usage_limit(self) -> None:
        stdout = json.dumps({"is_error": True, "result": "Claude AI usage limit reached"})
        completed = subprocess.CompletedProcess(args=[], returncode=1, stdout=stdout.encode("utf-8"), stderr=b"")
        with mock.patch.object(translate.subprocess, "run", return_value=completed):
            with self.assertRaises(UsageLimit):
                ClaudeCli("m", executable="C:/bin/claude.exe")("x")

    def test_other_cli_error_raises_cli_error(self) -> None:
        completed = subprocess.CompletedProcess(args=[], returncode=2, stdout=b"", stderr=b"unknown flag\nmore")
        with mock.patch.object(translate.subprocess, "run", return_value=completed):
            with self.assertRaisesRegex(CliError, "unknown flag"):
                ClaudeCli("m", executable="C:/bin/claude.exe")("x")

    def test_claude_from_path_inside_working_directory_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            planted = Path(tmp) / "claude.exe"
            with contextlib.chdir(tmp), mock.patch.object(translate.shutil, "which", return_value=str(planted)):
                with self.assertRaises(CliError):
                    ClaudeCli("m")
                self.assertEqual(ClaudeCli("m", executable=str(planted)).executable, str(planted))

    def test_claude_from_path_outside_working_directory_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as bin_dir, tempfile.TemporaryDirectory() as work_dir:
            found = str(Path(bin_dir) / "claude.exe")
            with contextlib.chdir(work_dir), mock.patch.object(translate.shutil, "which", return_value=found):
                self.assertEqual(ClaudeCli("m").executable, found)


if __name__ == "__main__":
    unittest.main()
