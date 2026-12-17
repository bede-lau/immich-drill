"""Monitor regression tests. No Docker or external network required."""
import contextlib
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

CLI = Path(__file__).resolve().with_name("immich-drill")
app = runpy.run_path(str(CLI))["main"].__globals__
WEBHOOK = "IMMICH_DRILL_WEBHOOK_URL"


class MonitorTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "backups").mkdir()
        env = patch.dict(os.environ, {WEBHOOK: ""})
        env.start()
        self.addCleanup(env.stop)

    def dump(self, stamp):
        path = self.root / "backups" / f"immich-db-backup-{stamp}-v3.4.2-pg14.sql.gz"
        path.write_bytes(b"fixture")
        return path

    def invoke(self, *flags):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(sys, "argv", [str(CLI), str(self.root), "--json", *flags]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = app["main"]()
        return code, json.loads(out.getvalue()), err.getvalue()

    def receiver(self, status=204):
        messages = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                messages.append((self.path, json.loads(body)))
                self.send_response(status)
                self.send_header("Location", "/redirect")
                self.end_headers()

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(server.server_close)
        thread = threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        os.environ[WEBHOOK] = f"http://127.0.0.1:{server.server_port}/secret?token=hidden"
        return messages

    def test_stale_uses_newest_filename_even_after_copy(self):
        messages = self.receiver()
        self.dump("20010101T000000")
        latest = self.dump("20010102T000000")
        with patch.dict(app, docker=self.fail):
            code, report, _ = self.invoke("--max-age-hours", "30")
        self.assertEqual((code, report["status"], report["checked"]), (1, "STALE", 0))
        self.assertEqual(report["dump"], latest.name)
        self.assertEqual(report["age_source"], "filename")
        self.assertEqual(report["notification"], "sent")
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0][0], "/secret?token=hidden")
        self.assertIn("STALE", messages[0][1]["content"])
        self.assertNotIn(latest.name, str(messages))

    def test_age_boundary_and_timezone(self):
        dump = self.dump("20260401T120000")
        stamp = datetime(2026, 4, 1, 11, tzinfo=timezone.utc).timestamp()
        zone = app["ZoneInfo"]("Europe/London")
        with patch("time.time", return_value=stamp + 30 * 3600):
            self.assertFalse(app["freshness"](dump, 30, zone)["stale"])
            self.assertTrue(app["freshness"](dump, 29, zone)["stale"])

    def test_renamed_dump_uses_mtime(self):
        dump = self.root / "old.sql"
        dump.write_text("fixture")
        os.utime(dump, (1, 1))
        code, report, _ = self.invoke("--dump", str(dump), "--version", "v3.4.2", "--max-age-hours", "1")
        self.assertEqual((code, report["age_source"]), (1, "mtime"))

    def test_future_timestamp_and_bad_dates_are_errors(self):
        for stamp in ("20990401T120000", "20991301T120000"):
            self.dump(stamp)
            code, report, _ = self.invoke("--max-age-hours", "30")
            self.assertEqual((code, report["status"]), (2, "ERROR"))

    def test_missing_snapshot_alert_excludes_local_error(self):
        messages = self.receiver()
        code, report, _ = self.invoke()
        self.assertEqual((code, report["status"]), (2, "ERROR"))
        self.assertIn("ERROR", messages[0][1]["content"])
        self.assertNotIn(report["error"], str(messages))

    def test_pass_silent_and_fail_redacted(self):
        messages = self.receiver()
        result = dict(status="PASS", checked=1, passed=1, eligible=2, external=0, results=[])
        with patch.dict(app, run=lambda args: result.copy()):
            self.assertEqual(self.invoke()[0], 0)
            self.assertFalse(messages)
            result.update(status="FAIL", passed=0, results=[
                dict(id="private", path="/family/photo", error="Missing original")])
            self.assertEqual(self.invoke()[0], 1)
        self.assertEqual(len(messages), 1)
        self.assertIn("0/1", messages[0][1]["content"])
        self.assertIn("1 missing", messages[0][1]["content"])
        self.assertNotIn("family", str(messages))
        self.assertNotIn("private", str(messages))

    def test_redirect_never_followed_and_delivery_failure_preserves_result(self):
        messages = self.receiver(307)
        code, report, err = self.invoke()
        self.assertEqual(len(messages), 1)
        self.assertEqual((code, report["notification"]), (2, "failed"))
        self.assertIn("HTTP 307", err)
        self.assertNotIn("hidden", err + str(report))

    def test_wait_then_continue_after_failure_without_overlapping(self):
        class Clock(datetime):
            @classmethod
            def now(cls):
                return cls.current

        Clock.current = datetime(2026, 1, 1, 2, 59, 59)
        observed = []

        def sleep(seconds):
            Clock.current += timedelta(seconds=seconds)

        def check(args):
            observed.append((Clock.now(), args.max_age_hours))
            if len(observed) == 2:
                raise KeyboardInterrupt
            sleep(25 * 3600)
            return 2

        with patch.dict(app, datetime=Clock, check_once=check), patch("time.sleep", sleep), \
                patch.object(sys, "argv", [str(CLI), str(self.root), "--daily", "03:00"]), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(app["main"](), 130)
        self.assertEqual(observed, [(datetime(2026, 1, day, 3), 30) for day in (1, 3)])

    def test_daily_reselects_snapshot_after_failure_and_stops_on_interrupt(self):
        self.dump("20010101T000000")
        out = io.StringIO()

        class Clock(datetime):
            current = datetime(2026, 1, 1, 3, 0, 15)

            @classmethod
            def now(cls):
                return cls.current

        def sleep(seconds):
            if Clock.current.day == 2:
                raise KeyboardInterrupt
            self.dump("20010102T000000")
            Clock.current += timedelta(days=1)

        with patch.dict(app, datetime=Clock, docker=self.fail), patch("time.sleep", sleep), \
                patch.object(sys, "argv", [str(CLI), str(self.root), "--daily", "03:00", "--json"]), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(app["main"](), 130)
        first, second = map(json.loads, out.getvalue().splitlines())
        self.assertEqual(first["status"], "STALE")
        self.assertEqual(first["max_age_hours"], 30)
        self.assertIn("20010101", first["dump"])
        self.assertIn("20010102", second["dump"])

    def test_reject_bad_options(self):
        for flag, value in [("--daily", "24:00"), ("--daily", "1:30"), ("--max-age-hours", "0"),
                            ("--max-age-hours", "nan"), ("--backup-timezone", "bad/zone")]:
            with self.subTest(value=value), self.assertRaises(SystemExit) as result:
                self.invoke(flag, value)
            self.assertEqual(result.exception.code, 2)
