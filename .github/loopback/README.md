# Offline client compatibility

The [manual workflow](../workflows/loopback.yml) checks model requests from
four pinned Linux x86-64 clients against both SDKs. The workflow accepts no
package names, URLs or commands. It runs only on the default branch and has
no scheduled, push or pull request trigger.

| Client | Entry point | Expected observation |
| --- | --- | --- |
| OpenAI Python | Chat Completions | Python SDK and six Stainless headers |
| Claude Code | Non-interactive print | Claude Code, headless |
| Codex | Exec with a custom Responses provider | Codex, headless, exec originator |
| Copilot CLI | Offline OpenAI-compatible provider | Runtime marker, unknown app |

Each job starts the client twice in one container, with a fresh temporary
home for each launch. A loopback server responds with HTTP 400 and forwards
nothing. Each launch must send a POST to a configured model route. A nonzero
client exit after the response is expected. The probe compares the ordered
allow-listed headers and route across observations, then checks the full
SDK results on each distinct input. The workflow discards container output
and reports pass or fail. It uploads no artifacts.

Hosted observations are for monitoring only. Follow the
[capture review process](../../CONTRIBUTING.md#capture-review) before
proposing evidence. No client dependency is included in either SDK.

## Local checks

Run from the repository root. The tests use Python 3.10 or later, a
loopback socket and the Rust example. They do not download or launch clients.

```sh
cargo build -p agent-ident --example identify --features serde --locked
PYTHONPATH=sdks/python/src python3 -m unittest discover .github/loopback
```

## Run one client

Use Linux x86-64, Docker with BuildKit, curl, Python with pip, and a trusted
checkout. Build the Rust example as above. Use a Linux x86-64 executable for
the container even when running Docker on a different platform.

```bash
set -euo pipefail
client=openai
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
python3 .github/loopback/packages.py fetch "$client" "$work/packages"
image="loopback-$client:local"
docker build --platform linux/amd64 --network none \
  --build-context packages="$work/packages" --build-arg CLIENT="$client" \
  -t "$image" .github/loopback
mode=noexec
if [[ "$client" == copilot ]]; then mode="exec"; fi
docker run --rm --init --platform linux/amd64 --network none \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  --pids-limit 256 --memory 4g \
  --tmpfs "/tmp:rw,$mode,nosuid,nodev,size=512m,mode=1777" \
  -v "$PWD/sdks/python/src:/sdk:ro" \
  -v "$PWD/target/debug/examples/identify:/identify:ro" "$image"
```

The fetch step uses the network. Docker may also need to pull the pinned
base image. Installation and capture run offline. Copilot needs an executable
temporary filesystem for its bundled native modules. No client inherits host
credentials. Only loopback may be up. The guard tolerates known inactive
Linux tunnel interfaces and rejects unexpected devices.

## Review an update

1. Review the vendor release and Linux x86-64 distribution independently.
   Change the corresponding file under `clients/`. Keep its adapter, mode,
   allowed model paths and timeout consistent with `client_config.py`.
   Package URLs must match the canonical provider and version exactly.
2. For a native client, verify the npm tarball against its published
   SHA-512 integrity value. Store the digest as lowercase hex with the
   `sha512:` prefix. Only the named executable is copied out of the archive.
   No lifecycle scripts run.
3. For OpenAI Python, use a clean CPython 3.12 Linux x86-64 environment to
   resolve the wheel set from PyPI. Review all direct and transitive changes.
   Record one exact version and SHA-256 per wheel in `requirements.lock`.
   The root wheel must match the version and digest in `clients/openai.json`.
   Offline pip installation verifies the hashes and dependency closure.
4. For a base image update, inspect the official Python image index and pin
   the Linux amd64 manifest digest in the Dockerfile. Check the glibc and
   Python ABI requirements of all four clients.
5. Run the tests and repeat the affected probes. Review any change to the
   expected observations before updating the checks.
