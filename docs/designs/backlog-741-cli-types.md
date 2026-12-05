# Backlog #741: a time and a month type, and a test that every date option is checked

Issue: https://github.com/sonderbot-ar/warren/issues/741 (from the gatekeeper on PR #740, `docs/designs/backlog-738-as-of-everywhere.md`) · Branch `backlog-741-cli-types` · Version v0.10.97 when merged.

Status: Done (dec.05.2026). Merged as v0.10.97 (PR #743, merge `807909c`); gatekeeper GO (3,581 passed, 10 skipped; ruff clean); CI green. Follow-up #744.

## Problem

v0.10.96 gave every typed day one check in the parser (`shared_kernel.cli.day`). Two typed dates that are not days still have none, and nothing stops a new day option from skipping the check:

1. **`run-grid --since`** (`domains/evaluation/__main__.py`) is a UTC time, `YYYY-MM-DDTHH:MM:SSZ`. It goes unchecked into `grid_run.spent_usd`, which compares it as text with `llm_calls.created_at` (stored as `strftime('%Y-%m-%dT%H:%M:%SZ')`, migration 0012). The option exists so a restarted grid run stays under the same spending cap. A mistyped value does not fail, it silently moves the cap: `2026-11-20t09:00:00z` (lower case) sorts after every stored time of that day, `yesterday` sorts after every digit, so the spend counted is $0 and the cap no longer holds. A time in the future does the same.
2. **`revenue-parts fetch --since`** (`domains/fundamentals/__main__.py`) is a month, `YYYY-MM`, compared as text with `fsn_client.file_period` (`2019-12`). the files are quarterly and the filter keeps `file_period >= since` (inclusive), so `2018-3` sorts after `2018-12` and silently skips all four 2018 files; `2018` fetches everything from 2018-01.
3. **No meta-test.** A new `--as-of` added without `type=day` would pass every test until someone types a bad date.

## Plan

**Step 0. This doc.**

**Step 1. A time type and a month type** (`shared_kernel/cli.py`, `domains/evaluation/__main__.py`, `domains/fundamentals/__main__.py`, `tests/shared_kernel/test_cli.py`, `tests/evaluation/test_cli_dates.py`, `tests/fundamentals/test_cli_dates.py` new).

- `utc_instant(text) -> str`: exactly `[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z` (ASCII, upper-case `T` and `Z`, the form `llm_calls.created_at` is stored in), a real time (`datetime.fromisoformat` on the text without its `Z`, which refuses `24:00:00` and a leap second `23:59:60`, unlike `strptime`'s `%S`), and not after now: read as UTC and compared with an aware `datetime.now(UTC)`; a time equal to now passes. Returns the text unchanged, since `spent_usd` compares text with text. Refusals: `expected YYYY-MM-DDTHH:MM:SSZ (UTC), got '…'` and `'…' is in the future: AI spend since then is always $0, so the cap would not hold`. The clock is read through `shared_kernel.cli._now()` so tests can pin it. `run-grid --dry-run` ignores `--since` (it prints no spend), as today.
- `month(text) -> str`: exactly `[0-9]{4}-(0[1-9]|1[0-2])`. Returns the text. Refusal: `expected YYYY-MM, got '…'`.
- `run-grid --since` takes `type=utc_instant`; `revenue-parts fetch --since` takes `type=month` (its default `2018-03` passes through the type, as argparse does for string defaults, and is valid).
- Tests: unit tests of both types (good values; refused: lower case `t`/`z`, missing `Z`, `+00:00`, a space for `T`, 24:00:00, 2019-02-30, a non-ASCII digit, empty, a future time with `_now` pinned; for months `2018-3`, `2018`, `2018-00`, `2018-13`, `2018-03-01`, empty). Through each command line: a bad value exits 2 with argparse's usage block and the `error: argument --since: …` line, nothing on standard output, no database opened; a good value reaches `run_grid`'s `since` and the month filter unchanged (stubs).
- Exit: suite, `ruff check .` and `ruff format --check .` green.

**Step 2. A test that every date option is checked** (`tests/shared_kernel/test_cli_options.py` new).

- For each command line (`domains.{fundamentals,analysis,evaluation,news,market,llm,orchestration}.__main__` and `webapp.__main__`), patch `argparse.ArgumentParser.parse_args` to record the parser it is called on and stop, then call `main([])`. Every command line builds its whole parser before its one `parse_args` call (checked: one call per module), so this sees the full tree without refactoring `main`.
- The patch raises a private exception, caught by the test. Root `main.py` only calls the orchestration `main`, so it is covered there. Walk the parser and its sub-parsers (`_SubParsersAction.choices`, recursively). Fail on any option named `--as-of`, `--actuals-as-of`, `--from`, `--to`, `--end` or `--since` whose `type` is not one of `day`, `month`, `utc_instant`; and on any option whose help text contains the substring `YYYY-MM` without one of those types. The failure names the module, the command and the option. A new day option under another name (`--start`) with a help text that says `YYYY-MM-DD`, as every day option does today, is caught by the help rule; one with no form in its help is not, and the doc for that option would be the miss.
- A sanity test that the walk finds the options #738 and Step 1 typed (for example `dcf --as-of`, `run-grid --since`, `revenue-parts fetch --since`), so a walk that silently finds nothing cannot pass.
- Exit: suite green; temporarily removing `type=day` from one option makes the test fail (checked by hand dec.05.2026: the first `--as-of` of the analysis command line as `type=str` failed both tests; not committed).

## Alternatives considered

- **`utc_instant` returns a `datetime`.** `spent_usd` and its tests take text in the stored form; returning the checked text keeps one form end to end. Rejected.
- **Accept `+00:00` or a space and normalise it.** More forms to explain for an engine-only option; the help names one form. Rejected.
- **Leave the future-time check out (parsing only, as #738 did).** A future `--since` is the one typed value that switches the spending cap off without any error; the check is one comparison. Taken in, said in the refusal.
- **Refactor every `main` to expose a `build_parser()`.** Cleaner for the meta-test but touches eight modules for a test's sake; patching `parse_args` reads the same parser. Rejected for now.

## Design review (dec.05.2026)

- **Explainer**: no blockers; every `main` builds its whole parser before its one `parse_args` call, and every date option but the two `--since` is already typed. Taken: the 2018 example corrected (all four quarterly files, not nine months); how the future check compares (aware UTC, now passes); leap seconds and `24:00` refused; where `_now` lives; `--dry-run` ignores `--since`; how the walk stops; `main.py` covered through orchestration; the help rule is a substring. Not taken: checking option names beyond the six, the help rule covers new names.
- Analyst and professor not run: argument parsing on engine-only command lines, no number or method.

## Files to change

- `shared_kernel/cli.py`, `domains/evaluation/__main__.py`, `domains/fundamentals/__main__.py`.
- Tests: `tests/shared_kernel/test_cli.py`, `tests/evaluation/test_cli_dates.py`, new `tests/fundamentals/test_cli_dates.py`, new `tests/shared_kernel/test_cli_options.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Product impact

None. The app never goes through these command lines; no output, field or code changes. No brief question is served, changed or broken.

## Data

None needed: argument parsing only, checked with stubs.
