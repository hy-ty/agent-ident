import http.client
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from client_config import ADAPTERS, ROOT, load_client
from probe import Failure, Server, capture, compare, evaluate, run
from protocol import MAX_BYTES, MAX_POSTS, baseline

BINARY = "target/debug/examples/identify"
CLIENT = load_client("copilot")
SPEC = baseline(CLIENT)
SAMPLE = (SPEC["route"], tuple(SPEC["signals"].items()))


class ProbeTests(unittest.TestCase):
    def test_filter_routes_names_and_output(self):
        marker = "private-marker"
        with Server(CLIENT) as server:
            thread = threading.Thread(target=server.serve_forever, args=(0.05,))
            thread.start()
            try:
                for method, path in (
                    ("GET", SPEC["route"]),
                    ("POST", "/control"),
                    ("POST", "/v1/messages"),
                    ("POST", SPEC["route"] + "?" + marker),
                ):
                    conn = http.client.HTTPConnection(*server.server_address, timeout=5)
                    conn.request(
                        method,
                        path,
                        marker,
                        {
                            "Authorization": marker,
                            "Cookie": marker,
                            "uSeR-aGeNt": marker,
                        },
                    )
                    self.assertEqual(conn.getresponse().status, 400)
                    conn.close()
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(server.samples, [(SPEC["route"], (("user-agent", marker),))])
        with (
            patch("probe.compare", return_value={"status": "unknown"}),
            self.assertRaisesRegex(Failure, "^signal_change$"),
        ):
            evaluate(CLIENT, server.samples, b"a" * 32)
        with socket.socket() as sock:
            self.assertNotEqual(sock.connect_ex(server.server_address), 0)

    def test_limits_never_truncate(self):
        with Server(CLIENT) as server:
            for _ in range(MAX_POSTS):
                server.record(*SAMPLE)
            self.assertFalse(server.overflow.is_set())
            server.record(*SAMPLE)
            self.assertTrue(server.overflow.is_set())
            self.assertEqual(len(server.samples), MAX_POSTS)
        for key, n, total in [
            ("x-app", 129, 0),
            ("user-agent", 513, 0),
            ("user-agent", 10, MAX_BYTES),
        ]:
            with Server(CLIENT) as server:
                server.total = total
                server.record(SPEC["route"], ((key, "x" * n),))
                self.assertTrue(server.overflow.is_set())
                self.assertEqual(server.samples, [])

    @patch("probe.command")
    def test_timeout_reaps_process_and_zero_posts_fail(self, command):
        with tempfile.TemporaryDirectory() as tmp:
            pid = Path(tmp) / "pid"
            command.return_value = (
                [
                    sys.executable,
                    "-c",
                    f"import os,time,pathlib;pathlib.Path({str(pid)!r}).write_text(str(os.getpid()));time.sleep(20)",
                ],
                {},
            )
            with self.assertRaisesRegex(Failure, "unavailable"):
                capture(replace(CLIENT, timeout_seconds=1))
            with self.assertRaises(ProcessLookupError):
                os.kill(int(pid.read_text()), 0)
        for code in (0, 1):
            command.return_value = ([sys.executable, "-c", f"exit({code})"], {})
            with self.assertRaisesRegex(Failure, "unavailable"):
                capture(CLIENT)

    @patch("probe.capture")
    def test_network_failure_stops_before_launch(self, launch):
        with patch("probe.check_network", side_effect=SystemExit("private-marker")):
            self.assertEqual(run(), {"status": "unsafe"})
        launch.assert_not_called()

    def test_expectations_and_parity(self):
        for client in [load_client(name) for name in ADAPTERS] + [
            load_client("copilot", ROOT / "comparisons")
        ]:
            spec = baseline(client)
            pairs = tuple(spec["signals"].items())
            self.assertEqual(compare(pairs, BINARY), spec["expected"])
            with patch("probe.compare", return_value=spec["expected"]):
                row = (spec["route"], pairs)
                report = evaluate(client, [row, row], b"a" * 32)
                self.assertEqual(report["posts"], 2)
                self.assertEqual(
                    report["digest"], evaluate(client, [row], b"a" * 32)["digest"]
                )
                self.assertNotEqual(
                    report["digest"], evaluate(client, [row], b"b" * 32)["digest"]
                )
                for change in [
                    pairs[1:],
                    pairs + pairs,
                    (("user-agent", "other"),),
                    (("user-agent", pairs[0][1] + " (extra)"), *pairs[1:]),
                ]:
                    with self.assertRaisesRegex(Failure, "signal_change"):
                        evaluate(client, [(row[0], change)], b"a" * 32)

    def test_regression_and_unstable(self):
        with patch(
            "probe.compare",
            return_value={"status": "matched", "app": {"rule": "other"}},
        ):
            with self.assertRaisesRegex(Failure, "regression"):
                evaluate(CLIENT, [SAMPLE], b"a" * 32)
            with self.assertRaisesRegex(Failure, "signal_change"):
                evaluate(CLIENT, [SAMPLE, ("/v1/responses", SAMPLE[1])], b"a" * 32)

    def test_candidate_multiplicity_and_order(self):
        with open("fixtures/cases.jsonl") as stream:
            case = next(
                c
                for c in map(json.loads, stream)
                if c["id"] == "claude-cli-surface-sdk-cli"
            )
        with patch("probe.subprocess.run") as rust:
            case["candidates"].reverse()
            rust.return_value = subprocess.CompletedProcess([], 0, json.dumps(case))
            self.assertEqual(compare(case["headers"]), case["expected"])
            case["candidates"] *= 2
            rust.return_value = subprocess.CompletedProcess([], 0, json.dumps(case))
            with self.assertRaisesRegex(Failure, "sdk_mismatch"):
                compare(case["headers"])
