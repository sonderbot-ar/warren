# Backlog #744: a parser builder per command line, an option test on public names, a floor for months

Issue: https://github.com/sonderbot-ar/warren/issues/744 (from the gatekeeper on PR #743, `docs/designs/backlog-741-cli-types.md`) · Branch `backlog-744-cli-parsers` · Version v0.10.98 when merged.

Status: Done (dec.05.2026). Merged as v0.10.98 (PR #746, merge `7f4bbef`); gatekeeper GO (3,604 passed, 10 skipped; ruff clean); CI green. No follow-up issue: every review note was taken in the PR.

## Problem

v0.10.97 added `tests/shared_kernel/test_cli_options.py`, which fails when a date option skips the shared checks. The gatekeeper left three non-blocking points:

1. **Checked by name.** The test finds a date option only by one of six names or a help text that says `YYYY-MM`. A new `--start` whose help says "first day" with no type would pass.
2. **argparse internals.** It reads `parser._actions` and `argparse._SubParsersAction`, private names a Python upgrade could change, and gets the parser by patching `parse_args` and calling `main([])`.
3. **No floor for `month`.** `shared_kernel.cli.month` accepts `0001-01`. The SEC's notes data sets start with `2009q1_notes` (listing page checked dec.05.2026), so a `revenue-parts fetch --since` before 2009 is a typo (`0018-03`, `1018-03`) that silently fetches every file.

## Plan

**Step 0. This doc.**

**Step 1. A `build_parser()` per command line** (`domains/{fundamentals,analysis,evaluation,news,market,llm,orchestration}/__main__.py`, `webapp/__main__.py`).

- Each `main` is split: `build_parser() -> argparse.ArgumentParser` holds every line that builds the parser, unchanged; `main(argv)` is `args = build_parser().parse_args(argv)` and what followed. No option, help text, default or behaviour changes (each `main` already built its whole parser before its one `parse_args` call, and nothing after it used the parser).
- Tests: the existing command-line tests pass unchanged; one new test per module that `build_parser()` returns a parser with the expected `prog` (`python -m domains.<name>`, `python -m webapp`, and `python main.py` for orchestration), a cheap pin that the function exists and is public.
- Exit: suite, `ruff check .`, `ruff format --check .` green.

**Step 2. The option test on public names, and every text option declared** (`tests/shared_kernel/test_cli_options.py`).

- Collect options by watching three public methods while each module's `build_parser()` runs: `ArgumentParser.add_argument`, and `add_argument_group` and `add_mutually_exclusive_group`, whose returned group gets its own `add_argument` watched. Each call returns the new `Action`; the test keeps it with the parser's `prog`, so the command is `prog` minus the root's (`revenue-parts fetch`). This sees options in mutually exclusive groups and those added to a sub-parser later (`report --as-of`), and never the placeholder argparse makes for a sub-command's help, since that one is not made through `add_argument`. No `_actions`, no `_SubParsersAction`, no patch of `parse_args`.
- **Rule A (by what the option is):** every argument that takes a value (`nargs` is not 0) with no type (`type` None, read as text) and no `choices` must be listed in `FREE_TEXT`, keyed by `(command line, command, option)` (a positional by its `dest`, as `news rebuild-events event_run_id`), and every listed name needs a reason in `WHY` ("a ticker; the command checks it against the universe", "a file path"…). 65 entries today, 20 names. A new value option with no type fails, whatever its name or help, until its author gives it a type or lists it where a reviewer sees it; a listed entry that is gone or now typed also fails, so the list cannot go stale. An option with a type of its own (`int`, `float`, `Path`, a parser function) passes Rule A by design: choosing a type is the declaration; Rule B still applies to it by name or help.
- **Rule B (kept):** an option named like a date (the six names) or whose help says `YYYY-MM` must use a check from `shared_kernel.cli`, now read as `getattr(type, "__module__", None) == "shared_kernel.cli"` (an untyped option has `type` None), so the month type with a floor (Step 3) counts.
- The sanity test stays: the collection finds `dcf --as-of`, `run-grid --since`, `revenue-parts fetch --since`, `report --as-of`, an option inside a mutually exclusive group and exactly 21 options with a date name (a count, so a lost one shows), so a collection that finds nothing cannot pass. A test adds an untyped `--start` to one parser and checks Rule A sees it unlisted.
- Checked by hand: removing `type=day` from one `--as-of` fails Rule B; adding an untyped `--start` fails Rule A (not committed).
- Exit: suite green.

**Step 3. A floor for months** (`shared_kernel/cli.py`, `domains/fundamentals/__main__.py`, `domains/fundamentals/fsn_client.py`, `tests/shared_kernel/test_cli.py`, `tests/fundamentals/test_cli_dates.py`).

- `shared_kernel.cli.month_from(first, why)` returns a month type that runs `month` and then refuses any month before `first` (`YYYY-MM`, compared as text, which is time order for this exact form): `'0018-03' is before 2009-01: the SEC's notes data sets start in 2009`. `month` itself stays as it is.
- `fsn_client.FIRST_MONTH = "2009-01"`, with the reason. `revenue-parts fetch --since` takes `month_from(FIRST_MONTH, ...)`. Its default `2018-03` passes. `2009-01` and `2009-02` pass (they mean "from 2009", and `2009q1`'s file period is `2009-03`).
- Tests: `0001-01`, `0018-03`, `2008-12` exit 2 with `argument --since: '…' is before 2009-01: …` (the refusal is an `ArgumentTypeError`, whose text argparse prints as is) and nothing opened; `2009-01` and `2009-03` reach the filter unchanged. `test_cli_options.py`'s check on `fetch --since` reads "a shared check", not `is month`.
- Exit: suite green.

## Alternatives considered

- **Walk `build_parser()` with `_actions`.** Still private. Watching the public `add_argument` reads the same options, with their parser.
- **Run sample command lines through `parse_args`** (the issue's suggestion). Needs a sample line per sub-command and cannot list options it was not told about, so it would not catch a new one. Kept only where tests already do it.
- **A tag on each option (`metavar="DATE"`) checked by the test.** Still relies on the author remembering to tag; the free-text list makes forgetting fail.
- **Put the floor inside `month`.** `month` is a generic shared check; the 2009 floor is a fact about one SEC source, so it lives beside that source's adapter.

## Files to change

- The eight `__main__.py` modules listed in Step 1.
- `shared_kernel/cli.py`, `domains/fundamentals/fsn_client.py`.
- Tests: `tests/shared_kernel/test_cli_options.py`, `tests/shared_kernel/test_cli.py`, `tests/fundamentals/test_cli_dates.py`.
- On merge: `docs/versions.md`, `docs/team-sync.md`. The build plan has no row for backlog items.

## Design review (dec.05.2026)

- **Explainer**: three blockers, all taken. (1) Wrapping `Action.__init__` would also see the placeholder argparse makes for a sub-command's help (`_ChoicesPseudoAction`, untyped); (2) the positional `event_run_id` has no option name to key by; (3) an `Action` does not know its parser, so the command could not be named. Fixed by watching `add_argument` (and the two group methods) instead, keyed by the parser's `prog`, positionals by `dest`. Also taken: the `is month` check moves to "a shared check"; Rule B reads `__module__` with a default; orchestration's `prog` is `python main.py`; the date count is exact (21), not a floor; the refusal path is `ArgumentTypeError`; FREE_TEXT is keyed per command, so a new `--ticker` elsewhere fails too; the listing date is cited. Noted, not changed: an option with its own type (`int`, `Path`) passes Rule A by design.
- Analyst and professor not run: argument parsing on engine-only command lines, no number or method.

## PR review (dec.05.2026)

- **Gatekeeper: GO** (3,602 passed, 10 skipped; ruff clean), with five small notes on the new test, all taken in the PR: `type=str` counts as plain text in Rule A; the sanity test checks `is day` and `is utc_instant` again, not names; the `--start` test runs Rule A itself, with no type and with `str`; a mutually exclusive group inside an argument group is watched too; the unused `monkeypatch` arguments are gone. Re-checked on the fix commit: GO.

## Product impact

None. The app never goes through these command lines; no output, field, code or text the app reads changes. No brief question is served, changed or broken.

## Data

None needed: parsing only, checked with stubs.
