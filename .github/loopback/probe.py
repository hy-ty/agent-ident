"""Compare real loopback requests in memory. Emit only bounded summaries."""

import contextlib
import hmac
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import agent_ident
from agent_ident._signals import SIGNAL_SPECS
from client_config import ROOT, load_client
from protocol import MAX_BYTES, MAX_POSTS, baseline

LIMITS = {name: size for name, _, size in SIGNAL_SPECS}


class Failure(Exception):
    pass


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

    timeout = 5

    def reject(self):
        self.send_response_only(400)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def send_error(self, *args, **kwargs):
        self.reject()

    def do_POST(self):
        # BaseHTTPRequestHandler normalizes a leading double slash.
        route = self.requestline.split()[1].partition("?")[0]
        if route in self.server.routes:
            pairs = tuple(
                (key.lower(), value)
                for key, value in self.headers.raw_items()
                if key.lower() in LIMITS
            )
            self.server.record(route, pairs)
        self.reject()


class Server(HTTPServer):
    def __init__(self, client):
        self.routes = client.paths
        self.samples = []
        self.total = 0
        self.overflow = threading.Event()
        super().__init__(("127.0.0.1", 0), Receiver)

    def record(self, route, pairs):
        # http.server decodes the header block with ISO-8859-1, one byte per character.
        self.total += sum(len(k) + len(v) for k, v in pairs)
        if (
            len(self.samples) >= MAX_POSTS
            or self.total > MAX_BYTES
            or any(len(v) > LIMITS[k] for k, v in pairs)
        ):
            self.overflow.set()
        elif not self.overflow.is_set():
            self.samples.append((route, pairs))

    def handle_error(self, request, client_address):
        pass


def capture(client):
    with Server(client) as server, tempfile.TemporaryDirectory() as home:
        base = f"http://127.0.0.1:{server.server_port}"
        args, env = command(client, base, home)
        thread = threading.Thread(
            target=server.serve_forever, args=(0.05,), daemon=True
        )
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
                    deadline = time.monotonic() + client.timeout_seconds
                    while proc.poll() is None and not server.overflow.wait(0.05):
                        if time.monotonic() >= deadline:
                            raise Failure("unavailable")
                finally:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
        finally:
            server.shutdown()
            thread.join()
    if server.overflow.is_set():
        raise Failure("unsafe")
    if not server.samples:
        raise Failure("unavailable")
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
    candidates = [
        c.to_dict()
        for c in agent_ident.candidates(agent_ident.Signals.from_headers(raw))
    ]
    actual = json.loads(rust.stdout)
    if actual["expected"] != result or sorted(
        actual["candidates"], key=canonical
    ) != sorted(candidates, key=canonical):
        raise Failure("sdk_mismatch")
    return result


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("ascii")


def evaluate(client, samples, key):
    spec = baseline(client)
    distinct = {pairs for _, pairs in samples}
    results = {pairs: compare(pairs) for pairs in distinct}
    route, first = samples[0]
    if (
        any(path != spec["route"] for path, _ in samples)
        or len(distinct) != 1
        or len(first) != len(spec["signals"])
        or dict(first) != spec["signals"]
    ):
        raise Failure("signal_change")
    if results[first] != spec["expected"]:
        raise Failure("regression")
    return {
        "status": "passed",
        "posts": len(samples),
        "digest": hmac.digest(key, canonical([route, first]), "sha256").hex(),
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


def run():
    try:
        check_network()
        key = sys.stdin.buffer.read(33)
        if len(key) != 32:
            raise Failure("unsafe")
        client = load_client((ROOT / "selected").read_text(encoding="ascii"))
        return evaluate(client, capture(client), key)
    except Failure as failure:
        return {"status": failure.args[0]}
    except (OSError, subprocess.SubprocessError):
        return {"status": "unavailable"}
    except (SystemExit, ValueError, KeyError, TypeError):
        return {"status": "unsafe"}


if __name__ == "__main__":
    print(canonical(run()).decode("ascii"))
