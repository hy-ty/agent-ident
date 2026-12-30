import base64
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from client_config import ADAPTERS, load_client
from discover import discover
from monitor import main, observe, parse_report, prepare, read_report, verify

CLIENT = load_client("copilot")
GOOD = {"status": "passed", "posts": 3, "digest": "a" * 64}
ERROR = {"status": "unavailable"}


class MonitorTests(unittest.TestCase):
    def test_closed_protocol(self):
        def wire(data):
            return json.dumps(data).encode() + b"\n"

        self.assertEqual(parse_report(wire(GOOD)), GOOD)
        for msg in [
            b"",
            b'{"status":"unsafe","status":"unavailable"}\n',
            wire(GOOD) + b"::warning::private-marker\n",
            b"x" * 513,
            wire({"status": "private-marker"}),
            wire({**GOOD, "extra": "private-marker"}),
            wire({**GOOD, "digest": "private-marker"}),
            *(wire({**GOOD, "posts": v}) for v in [True, 0, 65, "3"]),
        ]:
            self.assertEqual(parse_report(msg), {"status": "unsafe"})

    def test_bounded_output_and_timeout(self):
        for code, status in [
            ("print('x'*50000)", "unsafe"),
            ("import time;time.sleep(10)", "unavailable"),
        ]:
            with subprocess.Popen(
                [sys.executable, "-c", "import sys;sys.stdin.buffer.read();" + code],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ) as proc:
                try:
                    self.assertEqual(
                        read_report(proc, b"k" * 32, 1), {"status": status}
                    )
                finally:
                    proc.kill()

    @patch("monitor.observe")
    def test_retries_and_stability(self, observe):
        for sequence, expected in [
            ([ERROR, GOOD, {**GOOD, "posts": 5}], ("passed", [3, 5])),
            ([GOOD, {**GOOD, "digest": "b" * 64}], ("signal_change", [])),
            ([ERROR, ERROR], ("unavailable", [])),
            ([{"status": "unsafe"}], ("unsafe", [])),
        ]:
            observe.side_effect = sequence
            self.assertEqual(verify(CLIENT, "image", Path("binary")), expected)

    @patch("monitor.subprocess.run")
    def test_bad_download_stops_before_build(self, run):
        for code, count, status in [(1, 1, "unsafe"), (2, 2, "unavailable")]:
            run.reset_mock()
            run.return_value.returncode = code
            self.assertEqual(
                prepare(CLIENT, Path("."), Path("."), "image", None), status
            )
            self.assertEqual(run.call_count, count)

    @patch("monitor.subprocess.run")
    @patch("monitor.subprocess.Popen")
    @patch("monitor.read_report", side_effect=KeyboardInterrupt)
    def test_cancel_removes_only_this_container(self, read, popen, cleanup):
        proc = popen.return_value.__enter__.return_value
        proc.poll.return_value = None
        with self.assertRaises(KeyboardInterrupt):
            observe(CLIENT, "image", Path("binary"), b"k" * 32)
        proc.kill.assert_called_once()
        proc.wait.assert_called_once()
        args = popen.call_args.args[0]
        name = args[args.index("--name") + 1]
        self.assertRegex(name, r"^probe-[a-f0-9]{24}$")
        self.assertEqual(cleanup.call_args.args[0], ["docker", "rm", "-f", name])

    @patch("monitor.check")
    def test_disabled_and_restore(self, check):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(sys, "argv", ["monitor", "compare"]),
            redirect_stdout(io.StringIO()),
            patch.dict(
                os.environ,
                {
                    "LOOPBACK_DISABLED": "copilot",
                    "GITHUB_STEP_SUMMARY": str(Path(tmp) / "summary"),
                },
            ),
        ):
            self.assertTrue(main())
            check.assert_not_called()
            os.environ["LOOPBACK_DISABLED"] = ""
            self.assertTrue(main())
            self.assertEqual(
                [call.args[0].version for call in check.call_args_list],
                ["1.0.129", "1.0.128"],
            )


class DiscoveryTests(unittest.TestCase):
    @patch("discover.metadata")
    def test_native(self, read):
        version = "1.0.130"
        doc = {
            "version": version,
            "name": "@github/copilot-linux-x64",
            "os": ["linux"],
            "cpu": ["x64"],
            "dist": {
                "integrity": "sha512-" + base64.b64encode(b"x" * 64).decode(),
                "tarball": ADAPTERS["copilot"][2].format(version=version),
            },
        }
        read.return_value = doc
        self.assertIn("update available", discover("copilot"))
        for change in [
            {"deprecated": True},
            {"version": "1.0.131-beta.2"},
            {"cpu": ["arm64"]},
            {"dist": {}},
            {"libc": ["musl"]},
        ]:
            read.return_value = {**doc, **change}
            self.assertEqual(discover("copilot"), "unavailable")

    @patch("discover.metadata")
    def test_missing_platform_and_timeout(self, read):
        read.side_effect = [
            {"name": "@openai/codex", "version": "0.181.0"},
            {},
            {"name": "@openai/codex", "version": "0.181.0"},
            {},
        ]
        self.assertEqual(discover("codex"), "unavailable")
        self.assertTrue(read.call_args.args[0].endswith("/0.181.0-linux-x64"))
        read.reset_mock()
        read.side_effect = subprocess.TimeoutExpired(["private-marker"], 1)
        self.assertEqual(discover("openai"), "unavailable")
        self.assertEqual(read.call_count, 2)

    @patch("discover.metadata")
    def test_wheel(self, read):
        v = load_client("openai").version
        wheel = {
            "filename": f"openai-{v}-py3-none-any.whl",
            "yanked": False,
            "requires_python": ">=3.10",
            "digests": {"sha256": "0" * 64},
        }
        read.return_value = {"info": {"name": "openai", "version": v}, "urls": [wheel]}
        self.assertEqual(discover("openai"), "current " + v)
        wheel["yanked"] = True
        self.assertEqual(discover("openai"), "unavailable")
