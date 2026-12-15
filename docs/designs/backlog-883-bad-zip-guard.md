# Backlog #883: the `bad_zip` catch stays around the unzip, and repeat downloads of a broken file

Status: in progress (dec.15.2026). Branch `backlog-883-bad-zip-guard`. From the PR #882 gatekeeper (backlog #879).

## Problem

Since v0.10.146 (#879), `gdelt.read_file` (`domains/news/gdelt.py:196-227`) turns a file that passes its MD5 but can't be unpacked into `BadArchive`, recorded `bad_zip`. It catches `gdelt.ARCHIVE_ERRORS`, which holds broad errors: `OSError`, `RuntimeError` (and so `NotImplementedError`) and `ValueError` (and so `UnicodeDecodeError`). That is safe only because the `try` wraps the three in-memory zip calls and nothing else. If a later change moved a decode, a row parse, a file read or a download inside it, that code's own faults would be recorded as GDELT's broken file, quietly, with the window's coverage share the only trace. Nothing today stops such a change.

Item 2 of the issue: a `bad_zip` file is downloaded again on every `ingest` (#879 design, Plan item 4). The issue asks to count repeat downloads, and decide whether to stop retrying, only if a `bad_zip` row ever appears in the stored data.

## Plan

**Step 0: a test that fails if the guarded `try` grows.**

`tests/news/test_gdelt_archive_guard.py` reads `read_file`'s source with `inspect` and `ast` and checks the one `try` whose handler names `ARCHIVE_ERRORS`:

1. exactly one such `try` in `read_file`, with one handler and no `else` or `finally`;
2. its body is one `with` statement of at most three statements (list, one-member check, read);
3. every call inside it is one of `zipfile.ZipFile`, `io.BytesIO`, `archive.namelist`, `len`, `ValueError`, `archive.read`.

Tests: the real `read_file` passes; a copy of its shape passes; five edits of that copy each fail with the problem named (the decode moved inside, a parse call inside, the MD5 check inside, a second `try` on the same errors, a `finally` that downloads). Exit: all pass, and `python -m pytest -q`, `ruff check .` and `ruff format --check .` pass.

**Item 2: not built, the trigger is not met.** The newest data snapshot (`warren-20261210T104556Z`) predates migration 0028 (v0.10.146, dec.15.2026), so no stored `news_files` row can be `bad_zip` yet. The news data report already has a "Bad zip" column (#879), which is where a row would show first. The issue stays open for item 2 alone, as a watch.

## Alternatives considered

- **Narrow `ARCHIVE_ERRORS` instead.** Drop `OSError`, `RuntimeError` and `ValueError` and catch only zip-specific errors. Not possible without losing real broken files: `zipfile` itself raises those for a bzip2 method, an unknown method and a bad member name (the #879 analyst's tests).
- **A runtime check** (wrap only `zipfile` calls in a helper and catch there). Moves the same risk into the helper; the source test pins it where it is, at no runtime cost.
- **A grep test.** Fragile to formatting; the AST reads structure.
- **Count repeat downloads now** (a new `attempts` column). A migration for a case never seen; the issue itself made it conditional.

## Files to change

- `tests/news/test_gdelt_archive_guard.py` (new).
- This design doc; `docs/versions.md` and `docs/team-sync.md` after merge.

## Product impact

None. Tests only: no brief question, output, number, run, hash or stamp changes.

## Review

## Results
