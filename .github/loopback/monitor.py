"""Build locked clients and validate two independent, bounded observations."""

import argparse
import json
import os
import re
import secrets
import selectors
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from client_config import ADAPTERS, ROOT, load_client, unique_object
from protocol import FAILURES, MAX_POSTS, baseline

REPO = ROOT.parents[1]
MAX_REPORT = 512
QUIET = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}


def parse_report(raw):
    try:
        if len(raw) > MAX_REPORT or raw.count(b"\n") != 1 or not raw.endswith(b"\n"):
            raise ValueError
        doc = json.loads(raw.decode("ascii"), object_pairs_hook=unique_object)
        if isinstance(doc, dict):
            if doc.keys() == {"status"} and doc["status"] in FAILURES:
                return doc
            if (
                doc.keys() == {"status", "posts", "digest"}
                and doc["status"] == "passed"
                and type(doc["posts"]) is int
                and 1 <= doc["posts"] <= MAX_POSTS
                and isinstance(doc["digest"], str)
                and re.fullmatch("[0-9a-f]{64}", doc["digest"])
            ):
                return doc
    except (ValueError, RecursionError):
        pass
    return {"status": "unsafe"}


def read_report(proc, key, timeout):
    deadline = time.monotonic() + timeout
    proc.stdin.write(key)
    proc.stdin.close()
    data = bytearray()
    with selectors.DefaultSelector() as poll:
        poll.register(proc.stdout, selectors.EVENT_READ)
        while poll.select(deadline - time.monotonic()):
            chunk = os.read(proc.stdout.fileno(), MAX_REPORT + 1)
            if not chunk:
                code = proc.wait(timeout=max(0, deadline - time.monotonic()))
                if code and not data:
                    return {"status": "unavailable"}
                return parse_report(data) if not code else {"status": "unsafe"}
            data.extend(chunk)
            if len(data) > MAX_REPORT:
                return {"status": "unsafe"}
    return {"status": "unavailable"}


def observe(client, image, binary, key):
    name = "probe-" + secrets.token_hex(12)
    mode = "exec" if client.adapter == "copilot" else "noexec"
    command = [
        "docker",
        "run",
        "-i",
        "--rm",
        "--name",
        name,
        "--init",
        "--platform",
        "linux/amd64",
        "--network",
        "none",
        "--log-driver",
        "none",
        "--read-only",
        "--cap-drop",
        "ALL",
        "--security-opt",
        "no-new-privileges",
        "--pids-limit",
        "256",
        "--memory",
        "4g",
        "--tmpfs",
        f"/tmp:rw,{mode},nosuid,nodev,size=512m,mode=1777",
        "-v",
        f"{REPO}/sdks/python/src:/sdk:ro",
        "-v",
        f"{binary.resolve()}:/identify:ro",
        image,
    ]
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as proc:
        try:
            return read_report(proc, key, client.timeout_seconds + 15)
        except (BrokenPipeError, subprocess.TimeoutExpired):
            return {"status": "unavailable"}
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
                subprocess.run(
                    ["docker", "rm", "-f", name], timeout=10, check=False, **QUIET
                )


def verify(client, image, binary):
    key = secrets.token_bytes(32)
    reports = []
    for _ in range(2):
        report = observe(client, image, binary, key)
        if report["status"] == "unavailable":
            report = observe(client, image, binary, key)
        if report["status"] != "passed":
            return report["status"], []
        reports.append(report)
    if not secrets.compare_digest(reports[0]["digest"], reports[1]["digest"]):
        return "signal_change", []
    return "passed", [r["posts"] for r in reports]


def publish(message):
    print(message, flush=True)
    if summary := os.getenv("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as stream:
            print(message + "\n", file=stream)


def prepare(client, context, work, image, packages):
    if packages is None:
        for attempt in range(2):
            packages = work / f"packages-{attempt}"
            code = subprocess.run(
                [
                    sys.executable,
                    context / "packages.py",
                    "fetch",
                    client.adapter,
                    packages,
                ],
                check=False,
                **QUIET,
            ).returncode
            if code == 0:
                break
            if code != 2:
                return "unsafe"
        else:
            return "unavailable"
    elif not packages.is_dir():
        return "unavailable"
    build = subprocess.run(
        [
            "docker",
            "build",
            "--platform",
            "linux/amd64",
            "--network",
            "none",
            "--build-context",
            f"packages={packages}",
            "--build-arg",
            f"CLIENT={client.adapter}",
            "-t",
            image,
            context,
        ],
        check=False,
        **QUIET,
    )
    return "unsafe" if build.returncode else "passed"


def check(client, binary, packages=None, comparison=False):
    if not binary.is_file():
        publish("Identifier unavailable")
        return False
    spec = baseline(client)
    image = "loopback-" + secrets.token_hex(12)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        context = ROOT
        if comparison:
            context = shutil.copytree(ROOT, work / "context")
            shutil.copyfile(
                ROOT / "comparisons" / "copilot.json",
                context / "clients" / "copilot.json",
            )
        phase = "preparation"
        try:
            status = prepare(client, context, work, image, packages)
            counts = []
            if status == "passed":
                phase = "capture"
                status, counts = verify(client, image, binary)
        finally:
            subprocess.run(
                ["docker", "image", "rm", image], timeout=20, check=False, **QUIET
            )
    details = ""
    if counts:
        details = f" — {spec['route']}, POSTs {counts[0]} + {counts[1]}, stable, SDK results and candidates agree"
    publish(
        f"**{client.adapter} {client.version}** ({client.platform}, {client.mode}) {phase} — {status}{details}"
    )
    return status == "passed"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("client")
    parser.add_argument(
        "--binary", type=Path, default=REPO / "target/debug/examples/identify"
    )
    parser.add_argument(
        "--packages",
        type=Path,
        help="Local directory containing one package directory per client",
    )
    args = parser.parse_args()
    if args.client not in (*ADAPTERS, "compare"):
        raise ValueError("Unknown adapter")
    name = "copilot" if args.client == "compare" else args.client
    disabled = os.getenv("LOOPBACK_DISABLED", "").split()
    if set(disabled) - set(ADAPTERS):
        raise ValueError("Invalid disabled list")
    if name in disabled:
        publish(f"**{name}** — disabled")
        return True
    version = json.loads((REPO / "data/manifest.json").read_text())["ruleset_version"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Unexpected ruleset")
    publish(f"Ruleset {version} · monitoring only")
    client = load_client(name)
    if not check(client, args.binary, args.packages and args.packages / name):
        return False
    if args.client == "compare":
        previous = load_client(name, ROOT / "comparisons")
        if previous.version == client.version or not check(
            previous, args.binary, args.packages and args.packages / "copilot-old", True
        ):
            return False
        # Both must independently match the same literal template after expansion.
        publish(
            "Both releases match the reviewed baseline with only the client version changed."
        )
    return True


def cancel(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, cancel)
    try:
        sys.exit(0 if main() else 1)
    except (OSError, ValueError, subprocess.SubprocessError, KeyboardInterrupt):
        publish("Loopback check interrupted or unavailable.")
        sys.exit(1)
