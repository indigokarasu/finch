# Changelog

## [4.0.0] - unreleased

One Finch for Hermes, Claude Code, Claude Duet, Muse Code and the Muse app. Moving from 3.x: `skills/finch/platforms/hermes.md`.

### Changed
- **Finch is defined by six results** the user gets on every platform. Each platform has a guide for reaching them with its own history, memory, lists and scheduling.
- **Claude Duet and the Muse app need no script.** In Claude Code and Muse Code the script reads history and keeps the record, and the agent saves its own memory. In Hermes the script also writes memory.
- **Rules are proposed, not written.** Each one needs an exact quote from the user and their yes.
- **The tracker takes small changes.** The model no longer rewrites the whole record on every run.
- **Lessons from Finch's Muse port**, which ran for real: read messages directly, count a copied message once, treat a repeated correction as a fault to find, prove that a quiet week was quiet, and check that a moved entry arrived.
- **The skill folder now has the `skill.yaml`** that the Muse app needs.
- **A review that stops gets noticed.** The date of the last one is kept where another job or every session sees it.
- **SKILL.md is about 1,000 tokens**, plus one guide.

### Fixed
- The memory guard takes the same lock as Hermes's memory tool. It used its own lock file before and could write at the same moment.
- When rules alone are over the limit, nothing is removed. 3.x deleted everything else and wrote the file.
- The script writes only Hermes's memory. 3.x would have cut a Claude memory index down to Hermes's limit.
- Removing one entry no longer removes every line that contains its text.
- A history source that can't be read is reported as a gap, not as "nothing found".
- The install commands name paths that exist.

### Removed
- The scan and its ledger, server watchers, the mail reader, the forgetting curve, retired docs, and unasked edits to other skills. They remain in the 3.4.0 tag.

## [3.4.0] - 2026-11-15

### Fixed
- **SKILL.md matches the 3.3.0 scope.** `finch:scan` reads 4 sources (sessions, cron health, kanban, system). The claims that Finch reads email, calendar and Drive are gone, the retired `finch:work` checklist is replaced by a `finch:track` section, and the author field reads "Indigo Karasu" again.
- **All script test suites run in CI.** `tests/test_script_suites.py` runs every `scripts/test_*.py` (20 suites that CI never ran). Suites that need host-only state exit 77 and are reported as named skips, never as passes. Three suites that failed on a clean machine now use fixtures.
- **PII gate protects the public identity.** `check_no_pii.py` has a `PUBLIC_IDENTITY` allowlist and a `scrubbed_identity` check that fails when a scrub damages the author name.

### Changed
- **Publishing is gated.** `data/` is gitignored and the empty `data/activity_model.jsonl` is untracked. Docs replace the blind `git add -A` push to `main` with named staging, the PII gate and a CI-checked PR (`references/reference-file-workflow.md` § Publishing).
- **References reorganised.** `references/README.md` indexes every file by job. Retired executor and Gmail-scan docs moved to `references/retired/`; four empty stubs removed.
- **README** describes current behavior. **Evals:** one file, `evals/evals.json`, at 3.4.0, with cases for the tracker and the retired scope.

### Removed
- Six one-off edit scripts at the repo root (`improve_d5d6.sh`, `apply_pointers.sh`, `extract_and_point.py`, `extract_sections.sh`, `backup.sh`, `backup_skill.sh`) and the duplicate root `evals.json`.

## [3.3.0] - 2026-10-23

### Changed
- **Scope reset** — Finch observes and records only. The inbox/calendar/Drive scan and the task executor are retired. New `finch:track` keeps projects, in-flight tasks and todos from sessions, journals and logs (`data/ocas-finch/tracker.json` + `tracker.md`); project status is Mentor's call. See `references/inflight-tracker.md`.

## [3.2.1] - 2026-09-24

### Changed
- **SKILL.md progressive-disclosure pass** — the inline Scanning Gotchas list is now a curated top-traps set with pointers into `references/scanning-gotchas.md` / `references/finch-scan-pitfalls.md` (mixed recovery, table of contents, and path traps moved there); manual-run / 401 / cron-rebase detail moved to `references/manual-run-verification.md`; OKR rows moved into `references/okrs.md`.
- **Portability fix** — `scripts/finch_hooks_plugin.py` guards the POSIX-only `fcntl` import so `--help` and non-POSIX hosts degrade to an unlocked append instead of failing at import.
- **Test fix** — the HERMES_PROFILE path-doubling regression now asserts on the path relative to HERMES_HOME, so a TMPDIR that itself contains `profiles/` no longer produces a false failure.

## [3.2.0] - 2026-09-16

### Changed
- **Staged patch routing** — proposed skill patches mined from session corrections are staged under `{agent_root}/commons/data/ocas-forge/staged/{skill}/` for `ocas-fellow` evaluation before committing to production (staged-write-approval gate). MEMORY.md behavioral rules still apply immediately (priority 0); skill rebuilds go through staging.