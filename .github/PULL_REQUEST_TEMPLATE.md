## Summary

<!-- What changes and why. -->

## Evidence

<!-- For each changed rule, identify the source and the exact versions checked.
For new captures, complete the checklist in CONTRIBUTING.md under Capture review. -->

- [ ] Every new or changed rule cites pinned first-party evidence or a maintainer's verified personal-device loopback capture in `data/sources.jsonl`.
- [ ] No hosted CI observation was used as a source or fixture.
- [ ] I did not copy rules, regular expressions, ordering or test data from another rule set.

## Fixtures

- [ ] Added at least one real (non-synthetic, verified-source) positive case and one synthetic near-miss negative per new rule (`spec/versioning.md` §1.7).
- [ ] Listed below every existing case whose result changes (added, removed, changed, lower confidence):

## Privacy

- [ ] No requests or logs from production, employer, customer or other systems I do not own.
- [ ] No credentials, cookies, organization/session/device ids, prompts, internal host names or paths, or ticket numbers.

## Checks

- [ ] `cargo xtask validate`, `cargo xtask codegen --check`, `cargo xtask sync-python --check`
- [ ] `cargo test --workspace` and `pytest` in `sdks/python`
- [ ] Commits are signed off (`git commit -s`)
