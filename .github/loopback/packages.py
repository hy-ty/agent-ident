"""Fetch locked distributions on the host and install offline inside the image."""

import argparse
import hashlib
import platform
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

from client_config import ADAPTERS, ROOT, load_client

LOCK = ROOT / "requirements.lock"
PIP = [sys.executable, "-m", "pip", "--isolated", "--disable-pip-version-check"]
FLAGS = ["--only-binary=:all:", "--require-hashes", "--no-cache-dir"]


def check_lock(client, lock=LOCK):
    # Restrict the requirements file to exact pins. Reject pip options, URLs and includes.
    pins = {}
    for line in lock.read_text(encoding="ascii").splitlines():
        match = re.fullmatch(
            r"([a-z0-9-]+)==([0-9.]+) --hash=(sha256:[0-9a-f]{64})", line
        )
        if not match or match[1] in pins:
            raise ValueError("Invalid or duplicate wheel pin")
        pins[match[1]] = (match[2], match[3])
    if pins.get("openai") != (client.version, client.digest):
        raise ValueError("OpenAI distribution differs from the client configuration")


def check_archive(path, client):
    with path.open("rb") as stream:
        digest = hashlib.sha512()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if "sha512:" + digest.hexdigest() != client.digest:
        raise ValueError("Distribution integrity check failed")


def fetch(client, directory):
    directory.mkdir(exist_ok=False)
    if client.adapter == "openai":
        check_lock(client)
        result = subprocess.run(
            [
                *PIP,
                "download",
                *FLAGS,
                "--no-deps",
                "--index-url",
                "https://pypi.org/simple",
                "--python-version",
                "3.12",
                "--platform",
                "manylinux2014_x86_64",
                "--implementation",
                "cp",
                "--abi",
                "cp312",
                "--dest",
                directory,
                "-r",
                LOCK,
            ],
            check=False,
            capture_output=True,
        )
        if result.returncode:
            # pip uses the same exit code for transport and integrity errors.
            # Retry only recognized availability failures. Never echo diagnostics.
            message = result.stderr.lower()
            if b"hash" in message or not any(
                marker in message
                for marker in (
                    b"connection",
                    b"timed out",
                    b"no matching distribution",
                    b"temporary failure",
                    b"http error",
                    b"max retries exceeded",
                )
            ):
                raise ValueError("Wheel download failed validation")
            result.check_returncode()
    else:
        path = directory / "package.tgz"
        subprocess.run(
            [
                "curl",
                "--disable",
                "--fail",
                "--silent",
                "--show-error",
                "--max-time",
                "300",
                "--output",
                path,
                client.source,
            ],
            check=True,
        )
        check_archive(path, client)


def extract_binary(path, adapter, output):
    # Copy only the one executable into a fixed path. Never unpack archive paths.
    with tarfile.open(path, "r:gz") as package:
        found = False
        for member in package:
            if Path(member.name).name != adapter or member.isdir():
                continue
            if found or not member.isfile() or not 0 < member.size <= 512 * 1024 * 1024:
                raise ValueError("Invalid or ambiguous client executable")
            found = True
            with package.extractfile(member) as src, output.open("xb") as dest:
                shutil.copyfileobj(src, dest)
        if not found:
            raise ValueError("Missing client executable")
    output.chmod(0o755)


def install(client, directory):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("Expected Linux x86-64")
    if client.adapter == "openai":
        check_lock(client)
        # Resolve dependencies again offline to detect incomplete locks.
        subprocess.run(
            [
                *PIP,
                "install",
                *FLAGS,
                "--ignore-installed",
                "--no-index",
                "--find-links",
                directory,
                "-r",
                LOCK,
            ],
            check=True,
        )
    else:
        path = directory / "package.tgz"
        check_archive(path, client)
        extract_binary(path, client.adapter, Path("/usr/local/bin") / client.adapter)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["fetch", "install"])
    parser.add_argument("client", choices=ADAPTERS)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    operation = fetch if args.action == "fetch" else install
    try:
        operation(load_client(args.client), args.directory)
    except subprocess.CalledProcessError:
        sys.exit(2)
