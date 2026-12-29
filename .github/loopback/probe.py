"""Compare real loopback requests in memory. Emit only bounded summaries."""

import contextlib
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import agent_ident
from agent_ident._signals import SIGNAL_SPECS
from client_config import ROOT, load_client

ALLOWED = {name for name, _, _ in SIGNAL_SPECS}
OPENAI_CALL = """
import sys
from openai import OpenAI
client = OpenAI(base_url=sys.argv[1], api_key="unused", max_retries=0)
client.chat.completions.create(model="gpt-4o", messages=[dict(role="user", content="test")])
"""


def command(client, base, home):
    client = client.adapter
    env = {"HOME": home, "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8"}
    if client == "openai":
        return [sys.executable, "-c", OPENAI_CALL, base + "/v1"], env
    if client == "claude":
        env.update(
            ANTHROPIC_BASE_URL=base,
            ANTHROPIC_API_KEY="unused",
            CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC="1",
        )
        return ["claude", "-p", "test", "--max-turns", "1"], env
    if client == "codex":
        env["CODEX_HOME"] = home
        Path(home, "config.toml").write_text(
            'model_provider = "local_test"\n'
            "[model_providers.local_test]\n"
            'name = "Loopback"\n'
            f'base_url = "{base}/v1"\n'
            'wire_api = "responses"\n'
            "request_max_retries = 0\n"
            "stream_max_retries = 0\n"
        )
        return ["codex", "exec", "--skip-git-repo-check", "-m", "gpt-5", "test"], env
    if client == "copilot":
        env.update(
            COPILOT_PROVIDER_TYPE="openai",
            COPILOT_PROVIDER_BASE_URL=base + "/v1",
            COPILOT_MODEL="gpt-4o",
            COPILOT_OFFLINE="true",
        )
        return ["copilot", "-p", "test"], env
    raise ValueError("Unknown client")


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        route = self.path.partition("?")[0]
        if route in self.server.routes:
            pairs = tuple(
                (key.lower(), value)
                for key, value in self.headers.raw_items()
                if key.lower() in ALLOWED
            )
            self.server.samples.append((route, pairs))
        self.send_response(400)
        self.send_header("Content-Length", "0")
        self.end_headers()


class Server(ThreadingHTTPServer):
    def __init__(self, client):
        self.routes = client.paths
        self.samples = []
        super().__init__(("127.0.0.1", 0), Receiver)

    def handle_error(self, request, client_address):
        # Do not log request data, even on a disconnected socket.
        pass


def capture(client):
    with Server(client) as server, tempfile.TemporaryDirectory() as home:
        base = f"http://127.0.0.1:{server.server_port}"
        args, env = command(client, base, home)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with subprocess.Popen(
                args,
                env=env,
                cwd=home,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ) as proc:
                try:
                    code = proc.wait(timeout=client.timeout_seconds)
                except subprocess.TimeoutExpired:
                    code = "timeout"
                finally:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
        finally:
            server.shutdown()
            thread.join()
    if not server.samples or code == "timeout":
        raise SystemExit(
            f"No completed model probe (exit={code}, posts={len(server.samples)})"
        )
    return server.samples


def compare(pairs, binary="/identify"):
    raw = [(k, v.encode("latin-1")) for k, v in pairs]
    request = {"headers": [[k, {"hex": v.hex()}] for k, v in raw]}
    rust = subprocess.run(
        [binary],
        input=json.dumps(request).encode(),
        capture_output=True,
        timeout=5,
        check=True,
    )
    result = agent_ident.identify(raw).to_dict()
    if json.loads(rust.stdout)["expected"] != result:
        raise SystemExit("SDK mismatch")
    return result


def summarize(client, pairs, result):
    # Never print free-form fields, including SDK-extracted version strings.
    headers = dict(pairs)
    ua = headers.get("user-agent", "")
    app = result.get("app", {}).get("rule")
    sdk = result.get("sdk", {}).get("rule")
    surface = result.get("surface", {}).get("rule")
    version = client.version
    client = client.adapter
    if client == "openai":
        expected = (
            sdk == "openai.python.ua"
            and app is None
            and result["sdk"].get("version") == version
            and headers.keys() == ALLOWED - {"x-app", "originator"}
        )
    elif client == "claude":
        expected = (
            app == "claude.code.ua"
            and surface == "claude.code.sdk_cli"
            and ua == f"claude-cli/{version} (external, sdk-cli)"
            and headers.get("x-app") == "cli"
        )
    elif client == "codex":
        expected = (
            app == "codex.codex.ua"
            and surface == "codex.codex.codex_exec"
            and headers.get("originator") == "codex_exec"
            and result["app"].get("version") == version
        )
    else:
        # This is an observation about one provider, not a unique app identifier.
        expected = pairs == (
            ("user-agent", f"copilot-agent-runtime/{version}"),
        ) and result == {"status": "unknown"}
    return {
        "headers": sorted(headers.keys() & ALLOWED),
        "app_rule": app,
        "sdk_rule": sdk,
        "surface_rule": surface,
        "ua_has_client_version": version in ua,
        "status": result["status"],
        "expected": expected,
    }


def check_network():
    # Docker Desktop can expose inactive kernel tunnels even with --network none.
    tunnels = {
        "tunl0",
        "gre0",
        "gretap0",
        "erspan0",
        "ip_vti0",
        "ip6_vti0",
        "sit0",
        "ip6tnl0",
        "ip6gre0",
    }
    interfaces = {name for _, name in socket.if_nameindex()}
    if "lo" not in interfaces or interfaces - tunnels - {"lo"}:
        raise SystemExit("Unexpected network interface")
    for name in interfaces:
        flags = int(Path("/sys/class/net", name, "flags").read_text(), 16)
        if bool(flags & 1) != (name == "lo"):  # IFF_UP
            raise SystemExit("Expected only loopback to be up")


def run(client):
    check_network()
    runs = [capture(client) for _ in range(2)]
    samples = [sample for batch in runs for sample in batch]
    route, first = samples[0]
    results = {pairs: compare(pairs) for pairs in {pairs for _, pairs in samples}}
    stable = len(results) == 1 and all(path == route for path, _ in samples)
    report = summarize(client, first, results[first])
    report.update(
        client=client.adapter,
        version=client.version,
        route=route,
        posts=[len(batch) for batch in runs],
        stable=stable,
        parity=True,
        ruleset=agent_ident.RULESET_VERSION,
        network="loopback",
    )
    print(json.dumps(report, sort_keys=True))
    if not stable or not report["expected"]:
        raise SystemExit("Check the compatibility summary")


if __name__ == "__main__":
    run(load_client((ROOT / "selected").read_text(encoding="ascii")))
