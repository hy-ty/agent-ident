# Contributing

Thanks for helping keep the ruleset accurate. Please read this whole page
before opening a pull request.

## Ground rules

1. **Public, pinned evidence only.** Every rule cites at least one entry in
   `data/sources.jsonl` that is the client's own public source code, its
   vendor documentation, or a maintainer's [loopback capture](#capture-review).
   Pin public code to a specific commit or tag.
2. **No private traffic.** Never paste requests or logs from production
   systems, employers, customers or any system you do not own. Never include
   credentials, cookies, organization/session/device ids, prompts, internal
   host names or paths, or ticket numbers — not even redacted.
3. **Write it yourself.** Do not copy rules, regular expressions, ordering or
   test data from other rule sets. Use them only as hints to find primary
   evidence. Record such hints as `kind: "lead"` sources if useful; a lead
   never supports a rule on its own.
4. **No guessing.** If a client only sends a generic SDK User-Agent, it cannot
   be identified, and no rule should pretend otherwise.
5. **UTF-8 text only.** The repository does not accept binary files, including
   images and archives. `cargo xtask scan-public` rejects files containing
   NUL bytes or invalid UTF-8. Use the JSON hex representation in fixtures
   for raw header bytes.

## Capture review

Use hosted CI to spot changes. Keep its observations out of the ruleset and
fixtures, even if a maintainer started the run. To investigate a signal,
check a pinned first-party source or follow the steps below on a personal
device. The [evidence policy](spec/versioning.md#15-sourcesjsonl) applies to
every client.

### Reproduce the observation

1. Verify the official distribution and record its version, platform and
   digest. Start the client with a clean profile and an empty test directory.
   Use dummy credentials where supported. Never import a working session.
2. Point the client at a maintainer-controlled loopback listener. Block
   external traffic during capture. Return a fixed error without forwarding
   the request. If the client cannot run this way, stop and record the gap.
3. Inspect only the [nine allowed headers](spec/matching.md#21-allow-list)
   in memory. Preserve duplicates and order. Discard query strings, bodies,
   credentials and client output. Check values for private data even in
   allowed headers. Discard unsafe samples entirely.
4. Repeat from a fresh profile. Distinguish model requests from startup and
   control traffic. Limit the claim to the observed entry point, provider,
   authentication mode and request type. Check related clients for shared
   runtime markers before attributing an app.

### Maintainer checklist

Copy this checklist into the review. Use only public facts and identifiers.

- [ ] Record the client version, distribution digest, platform, entry point,
      provider, authentication mode, request type and reproduction steps.
- [ ] Confirm loopback isolation, repeatability and privacy review. Include
      no raw logs or requests. Keep CI output limited to bounded summaries.
- [ ] List the source, rule and fixture IDs and any related clients checked.
      Confirm the non-synthetic example preserves the exact safe values.
      Include a synthetic near miss and document any limits on attribution.
- [ ] Record the review decision and date. Only a maintainer who checked
      the evidence may mark a source verified. For accepted captures use
      `self_capture`, `loopback_capture`, `own_work` and `CC0-1.0`. Record
      `client_version`, reproduction details in `notes` and the actual
      `verified_at` date. Keep unconfirmed observations out of the data.

## Adding or changing a rule

1. Add or update the product in `data/products.jsonl` (ids are lowercase,
   `^[a-z][a-z0-9_]{0,63}$`, and are never reused).
2. Add the evidence to `data/sources.jsonl`.
3. Add the rule to `data/rules.jsonl` (see `spec/matching.md` §4).
4. Add at least one non-synthetic positive case (with a pinned, verified
   source) and at least one synthetic near-miss negative to
   `fixtures/cases.jsonl`. A near-miss negative contains one of the rule's
   anchor literals (a `ua_product` name, the `ua_lead` phrase or a
   `header_eq` value) in the header that anchor reads, but does not produce
   the rule as a candidate. See `fixtures/README.md` and
   `spec/versioning.md` §1.7.
5. Run:

   ```sh
   cargo xtask validate --write-manifest
   cargo xtask codegen
   cargo xtask sync-python
   cargo test --workspace
   (cd sdks/python && pytest)
   ```

6. In the pull request, list every existing case whose result changes.

Confidence is `medium` unless the evidence shows the signal is unique to one
value within the verified versions **and** the fixtures contain a near-miss
negative from the same family (`spec/output.md` §6).

## Code changes

* Specification first: a behaviour change starts as a change to `spec/` and
  `fixtures/`, then every SDK follows.
* Rust: `cargo fmt --all`, `cargo clippy --workspace --all-targets -- -D warnings`.
* Python: `ruff check`, `ruff format`, `mypy --strict src`.

## Sign-off

Contributions are accepted under the repository licenses (code: MIT OR
Apache-2.0; data, fixtures, schemas and spec: CC0-1.0). Sign off every commit
(`git commit -s`) to certify the
[Developer Certificate of Origin](https://developercertificate.org/), i.e.
that you have the right to submit the material under these terms.
