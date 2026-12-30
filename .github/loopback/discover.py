"""Read official stable release metadata. Never install or modify pins."""

import base64
import json
import re
import subprocess
import sys

from client_config import ADAPTERS, load_client
from monitor import publish


def metadata(url):
    result = subprocess.run(
        [
            "curl",
            "--disable",
            "--fail",
            "--silent",
            "--max-time",
            "20",
            "--max-filesize",
            "8388608",
            url,
        ],
        capture_output=True,
        check=True,
        timeout=25,
    )
    return json.loads(result.stdout)


def stable(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", value
    ):
        raise ValueError("No stable version")
    return value


def latest(name):
    if name == "openai":
        doc = metadata("https://pypi.org/pypi/openai/json")
        version = stable(doc["info"]["version"])
        if doc["info"]["name"] == name and any(
            f["filename"] == f"openai-{version}-py3-none-any.whl"
            and f["yanked"] is False
            and f["requires_python"] in {">=3.9", ">=3.10", ">=3.11", ">=3.12"}
            and re.fullmatch("[a-f0-9]{64}", f["digests"]["sha256"])
            for f in doc["urls"]
        ):
            return version
        raise ValueError("No compatible wheel")
    package = ADAPTERS[name][2].split("/-/")[0]
    doc = metadata(package + "/latest")
    version = stable(doc["version"])
    if doc.get("deprecated") or doc.get("name") != package.removeprefix(
        "https://registry.npmjs.org/"
    ):
        raise ValueError("Unexpected release")
    platform_version = version
    if name == "codex":
        platform_version += "-linux-x64"
        doc = metadata(package + "/" + platform_version)
    if (
        doc["name"] != package.removeprefix("https://registry.npmjs.org/")
        or doc["version"] != platform_version
        or doc.get("deprecated")
        or doc["os"] != ["linux"]
        or doc["cpu"] != ["x64"]
        or doc.get("libc", ["glibc"]) != ["glibc"]
        or doc["dist"]["tarball"] != ADAPTERS[name][2].format(version=version)
        or not doc["dist"]["integrity"].startswith("sha512-")
        or len(base64.b64decode(doc["dist"]["integrity"][7:], validate=True)) != 64
    ):
        raise ValueError("No compatible native package")
    return version


def discover(name):
    pinned = load_client(name).version
    for _ in range(2):
        try:
            version = latest(name)
        except (
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OSError,
            subprocess.SubprocessError,
        ):
            continue
        if tuple(map(int, version.split("."))) > tuple(map(int, pinned.split("."))):
            return f"update available {pinned} → {version}"
        if version == pinned:
            return f"current {pinned}"
    return "unavailable"


if __name__ == "__main__":
    failed = False
    for name in ADAPTERS:
        status = discover(name)
        publish(f"**{name}** — {status}")
        failed |= status == "unavailable"
    sys.exit(int(failed))
