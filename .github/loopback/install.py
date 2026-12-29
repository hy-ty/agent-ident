"""Install one verified Linux x64 distribution. Never execute package hooks."""

import base64
import hashlib
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

PACKAGES = {
    "claude": (
        "@anthropic-ai/claude-code-linux-x64/-/claude-code-linux-x64-2.1.353.tgz",
        "LLVrbo5J4D4//6I7dIgjByiWa11cKTS4Urj61LyE454PR8oa4jnp9xmDXqTihZ9qd6tvGhVaxwHvUBsM2htqcg==",
    ),
    "codex": (
        "@openai/codex/-/codex-0.180.0-linux-x64.tgz",
        "J4NDVus5omTCK+onN+a8KFUcXmP2ddc3FB/FPikrGQfIU5eJyMZ/5gu5bvp49+9pbbvx2YwO6VDMqmT+arcyQg==",
    ),
    "copilot": (
        "@github/copilot-linux-x64/-/copilot-linux-x64-1.0.129.tgz",
        "1LcDFLzfkcIRhGK4nyaPLaASjb28THwld+Q1ZLLihVL1ok1AjRk0y7BRzvVvaefQnd1nDTAybAuq/6/XGqw8Rw==",
    ),
}
WHEEL = (
    "https://files.pythonhosted.org/packages/f3/61/ece77de9ae7836ad65189d32c01ad19cb646e65fb3255d77ba7e7c919796/"
    "openai-3.76.1-py3-none-any.whl#sha256=7f19d5b371e35f9b95d78b1c2102ce50081dae78ff322d920bdc5b1a9de25eb8"
)


def install(client):
    if client == "openai":
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "--only-binary=:all:", WHEEL],
            check=True,
        )
        return
    url, integrity = PACKAGES[client]
    with tempfile.TemporaryFile() as archive:
        with urllib.request.urlopen("https://registry.npmjs.org/" + url, timeout=90) as src:
            shutil.copyfileobj(src, archive)
        archive.seek(0)
        if hashlib.file_digest(archive, "sha512").digest() != base64.b64decode(integrity):
            raise ValueError("Distribution integrity check failed")
        archive.seek(0)
        with tarfile.open(fileobj=archive) as package:
            package.extractall(filter="data")
    binary, = (p for p in Path("package").rglob(client) if p.is_file())
    binary.chmod(0o755)
    Path("/usr/local/bin", client).symlink_to(binary.resolve())


if __name__ == "__main__":
    install(sys.argv[1])
