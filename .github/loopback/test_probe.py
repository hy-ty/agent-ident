import http.client
import json
import threading
import unittest

from probe import Server, compare, summarize


class ProbeTests(unittest.TestCase):
    def test_filter_routes_names_and_output(self):
        marker = "private-marker"
        with Server("copilot") as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                for path in ("/v1/messages", "/v1/chat/completions?ignore"):
                    conn = http.client.HTTPConnection(*server.server_address, timeout=5)
                    conn.request("POST", path, marker, {
                        "Authorization": marker, "Cookie": marker, "uSeR-aGeNt": marker,
                    })
                    self.assertEqual(conn.getresponse().status, 400)
                    conn.close()
            finally:
                server.shutdown()
                thread.join()
        self.assertEqual(server.samples, [("/v1/chat/completions", (("user-agent", marker),))])
        report = summarize("copilot", server.samples[0][1], {"status": "unknown"})
        self.assertFalse(report["expected"])
        self.assertNotIn(marker, json.dumps(report))

    def test_runtime_observation_is_not_an_app_match(self):
        pairs = (("user-agent", "copilot-agent-runtime/1.0.129"),)
        result = compare(pairs, "target/debug/examples/identify")
        self.assertTrue(summarize("copilot", pairs, result)["expected"])
        self.assertFalse(summarize("copilot", pairs * 2, result)["expected"])

    def test_fixture_parity(self):
        with open("fixtures/cases.jsonl") as stream:
            cases = {case["id"]: case for case in map(json.loads, stream)}
        case = cases["claude-cli-surface-sdk-cli"]
        pairs = [(k.lower(), v) for k, v in case["headers"]]
        result = compare(pairs, "target/debug/examples/identify")
        self.assertEqual(result, case["expected"])
        self.assertTrue(summarize("claude", pairs, result)["expected"])
        self.assertFalse(summarize("copilot", pairs, result)["expected"])
