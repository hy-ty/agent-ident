# Offline client compatibility

The [compatibility workflow](../workflows/loopback.yml) checks model requests from
four pinned Linux x86-64 clients against both SDKs. The workflow accepts no
package names, URLs or commands. It runs only on the default branch.

The weekly run is scheduled for Friday at 04:00 Singapore time (Thursday
at 20:00 UTC). It checks all four clients and queries upstream releases.
Manual runs remain available. Pushes and pull requests do not trigger this
workflow.

| Client | Entry point | Expected observation |
| --- | --- | --- |
| OpenAI Python | Chat Completions | Python SDK and six Stainless headers |
| Claude Code | Non-interactive print | Claude Code, headless |
| Codex | Exec with a custom Responses provider | Codex, headless, exec originator |
| Copilot CLI | Offline OpenAI-compatible provider | Runtime marker, unknown app |

Use **Run workflow** on the default branch. Choose `all`, an individual
client, or `compare` for both reviewed Copilot releases. Runs share one
concurrency group. The independent discovery job in a full run reads PyPI
and npm release metadata, including the Codex Linux package. It never
installs a discovered release, updates a pin or writes to the repository.
Pull requests run synthetic tests only.

Each observation gets a new container and temporary home. Only loopback
may be active. The server forwards nothing and returns HTTP 400. Nonzero
client exits after a model POST are expected. Other requests are ignored.
A launch is limited to 45 seconds, 64 model POSTs and 128 KiB of allowed
headers. Each connection has a five-second read timeout. Oversized values
are rejected. The container has 4 GiB of memory, a 256-process limit, a
read-only root and 512 MiB of temporary storage. Only Copilot needs an
executable temporary mount for its native modules.

Both SDKs must agree on the complete result and candidate multiset for
each distinct input. The reviewed templates in `baselines/` specify exact
signals and expected results for each mode. Only explicit `{version}` slots
vary between reviewed versions. Within a run the controller checks HMACs
of the route and ordered header pairs using a fresh key passed over stdin.
Reports are size-limited and validated before formatting. No key, digest,
raw request, client output or exception text goes into summaries, caches
or artifacts. The reported versions come from the pins or validated
registry metadata.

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

```sh
python3 .github/loopback/monitor.py openai
python3 .github/loopback/monitor.py compare
python3 .github/loopback/discover.py
```

Use `--binary PATH` for an alternate Linux identifier. Package fetch and the
base image pull need network access. Installation and probes run offline.
No client inherits host credentials. The network guard tolerates known
inactive Linux tunnel interfaces and rejects unexpected devices.

## Respond to a failure

- `unavailable` indicates a download, startup or timeout problem or no model
  POST. Transient downloads and missing observations get one retry. Check
  distribution availability and rerun the individual client.
- `signal_change` includes route, header, version or stability differences.
  Reproduce locally before reviewing a baseline change. Request counts
  are diagnostic only.
- `regression` or `sdk_mismatch` requires checking attribution and SDK parity.
  Block affected changes until a regression test explains the difference.
- `unsafe` includes installation, isolation, limit and output validation
  failures. Stop the affected probe. For potential exposure, disable the
  workflow, cancel active jobs and follow [SECURITY.md](../../SECURITY.md).

Set the repository variable `LOOPBACK_DISABLED` to space-separated adapter
names to skip those probes, including comparisons. Discovery remains
independent. To restore a client, revert the affected pins and baseline to
a reviewed revision, run the synthetic checks, remove its name from the
variable and dispatch the single-client job. Verify the two POST counts,
stability and SDK agreement before resuming full runs.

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
5. Review the version list and literal fields under `baselines/`. For
   Copilot, retain the other reviewed pin in `comparisons/copilot.json`
   and run `compare`. Both must match the same template.
6. Run the tests and repeat the affected probes. Review any change to the
   expected observations before updating the checks.
