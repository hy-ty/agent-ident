"""Validate the fixed catalog before fetching a package or launching a client."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CHAT = "/v1/chat/completions"
RESPONSES = "/v1/responses"
# Each adapter has one trusted distribution and one supported entry point.
ADAPTERS = {
    "openai": ("chat", {CHAT}, "https://pypi.org/project/openai/{version}/"),
    "claude": (
        "print",
        {"/v1/messages"},
        "https://registry.npmjs.org/@anthropic-ai/claude-code-linux-x64/-/claude-code-linux-x64-{version}.tgz",
    ),
    "codex": (
        "exec",
        {RESPONSES},
        "https://registry.npmjs.org/@openai/codex/-/codex-{version}-linux-x64.tgz",
    ),
    "copilot": (
        "offline",
        {CHAT, RESPONSES},
        "https://registry.npmjs.org/@github/copilot-linux-x64/-/copilot-linux-x64-{version}.tgz",
    ),
}


@dataclass(frozen=True)
class Client:
    adapter: str
    version: str
    platform: str
    source: str
    digest: str
    mode: str
    paths: tuple[str, ...]
    timeout_seconds: int


def unique_object(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Duplicate configuration key")
    return dict(pairs)


def load_client(name, directory=ROOT / "clients"):
    if name not in ADAPTERS:
        raise ValueError("Unsupported client")
    mode, routes, source = ADAPTERS[name]
    raw = (directory / f"{name}.json").read_text(encoding="utf-8")
    data = json.loads(raw, object_pairs_hook=unique_object)
    if not isinstance(data, dict) or data.keys() != Client.__annotations__.keys():
        raise ValueError("Unexpected configuration fields")
    version = data["version"]
    if not isinstance(version, str) or not re.fullmatch(
        r"[0-9]+\.[0-9]+\.[0-9]+", version
    ):
        raise ValueError("Expected a stable client version")
    digest = r"sha256:[a-f0-9]{64}" if name == "openai" else r"sha512:[a-f0-9]{128}"
    paths = data["paths"]
    if not (
        data["adapter"] == name
        and data["mode"] == mode
        and data["platform"] == "linux/amd64"
        and data["source"] == source.format(version=version)
        and isinstance(data["digest"], str)
        and re.fullmatch(digest, data["digest"])
        and isinstance(paths, list)
        and paths
        and all(isinstance(p, str) and p in routes for p in paths)
        and len(set(paths)) == len(paths)
        and type(data["timeout_seconds"]) is int
        and 1 <= data["timeout_seconds"] <= 45
    ):
        raise ValueError("Invalid client settings")
    data["paths"] = tuple(paths)
    return Client(**data)
