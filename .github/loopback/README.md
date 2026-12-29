# Loopback compatibility checks

The [workflow](../workflows/loopback.yml) tests four Linux x86-64 client
distributions against the Rust and Python implementations. Each matrix job
downloads one pinned client during image construction. Only the top-level
distributions have pinned checksums. The base image and transitive Python
wheels can change between builds.

The probe runs with only the loopback interface, an empty temporary home,
no credentials and no mounted checkout beyond the read-only Python SDK and
Rust example. The endpoint returns HTTP 400 and never forwards requests.
Client exit codes can therefore be nonzero. Success requires model POSTs in
two separate launches, stable allow-listed header pairs and equal SDK results.

| Client | Mode | Expected observation |
| --- | --- | --- |
| OpenAI Python | Chat Completions | Python SDK and Stainless headers |
| Claude Code | Non-interactive print | Same CLI identity and headless surface as the shared example |
| Codex | Exec with a custom Responses provider | Headless Codex with its exec originator |
| Copilot CLI | Offline OpenAI-compatible provider | Only a runtime User-Agent and an unknown result |

Only Copilot needs an executable temporary filesystem to load its bundled
native modules. It still runs without Linux capabilities or external networking.

Only a bounded summary is written to the job log and step summary. Raw
headers, bodies and client output are never exported. No artifacts are
uploaded. A stable result only describes this specific mode and platform.
It does not verify a source or promote a new rule.

Run the collector tests from the repository root with Python 3.10 or later.

```sh
cargo build -p agent-ident --example identify --features serde --locked
PYTHONPATH=sdks/python/src python3 -m unittest discover .github/loopback
```
