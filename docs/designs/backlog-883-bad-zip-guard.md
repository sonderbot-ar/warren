# Backlog #883: the `bad_zip` catch stays around the unzip, and repeat downloads of a broken file

Status: merged (dec.15.2026) as v0.10.147, PR #886 (merge `c4b77cd`), after CI and a gatekeeper GO. Branch `backlog-883-bad-zip-guard`. From the PR #882 gatekeeper (backlog #879).

## Problem

Since v0.10.146 (#879), `gdelt.read_file` (`domains/news/gdelt.py:196-227`) turns a file that passes its MD5 but can't be unpacked into `BadArchive`, recorded `bad_zip`. It catches `gdelt.ARCHIVE_ERRORS`, which holds broad errors: `OSError`, `RuntimeError` (and so `NotImplementedError`) and `ValueError` (and so `UnicodeDecodeError`). That is safe only because the `try` wraps the in-memory unzip and nothing else: open the bytes as a zip (`zipfile.ZipFile(io.BytesIO(content))`), list it (`namelist`), check it holds one member (`len`, `raise ValueError`), read that member (`read`). If a later change moved a decode, a row parse, a file read or a download inside it, that code's own faults would be recorded as GDELT's broken file, quietly, with the window's coverage share the only trace. Nothing today stops such a change.

Item 2 of the issue: a `bad_zip` file is downloaded again on every `ingest` (#879 design, Plan item 4). The issue asks to count repeat downloads, and decide whether to stop retrying, only if a `bad_zip` row ever appears in the stored data.

## Plan

**Step 0: a test that fails if the guarded `try` grows.**

`tests/news/test_gdelt_archive_guard.py` reads `read_file`'s source with `inspect` and `ast` and checks the one `try` whose handler names `ARCHIVE_ERRORS`:

1. exactly one such `try` in `read_file`, with one handler and no `else` or `finally`;
2. its body is one `with` statement of at most three statements (list, one-member check, read);
3. every call inside it is one of `zipfile.ZipFile`, `io.BytesIO`, `archive.namelist`, `len`, `ValueError`, `archive.read` (by name; an attribute read is not a call, noted in the test);
4. the handler is exactly the name `ARCHIVE_ERRORS`, and the zip is opened once, as `zipfile.ZipFile(io.BytesIO(content))`;
5. `ARCHIVE_ERRORS` equals the seven errors reviewed in #879 (`docs/designs/backlog-879-bad-zip.md`), and no function in `gdelt.py` but `read_file` catches it.

Tests (`guard_problems(source)` returns the list of problems, so each failure is named): the real `read_file` passes; `GOOD`, an inline string of its shape, passes; seven edits of `GOOD` each return the named problem (the decode moved inside, a parse call inside, the MD5 check inside, a second `try` on the same errors, the zip opened from a path, a broader handler, a `finally` that downloads); the tuple and the one-function scan. Exit: all pass, and `python -m pytest -q`, `ruff check .` and `ruff format --check .` pass.

**Item 2: not built, the trigger is not met.** The trigger: a `news_files` row with status `bad_zip` in a stored database. The newest data snapshot (`/mnt/project-files/warren-data/warren-20261210T104556Z`) predates migration 0028 (v0.10.146, dec.15.2026), so no stored `news_files` row can be `bad_zip` yet. The news data report already has a "Bad zip" column (#879), which is where a row would show first. The issue stays open for item 2 alone, as a watch.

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

Design review dec.15.2026 (explainer and analyst; no professor, as no method or teaching claim changes; no product lead, as the product impact is none).

- **Analyst: accept with changes.** Blocker 1, `zipfile.ZipFile(entry.url)` passed, since arguments weren't checked: taken (the zip must be opened from `io.BytesIO(content)`). Blocker 2, the handler was found by substring, so `ARCHIVE_ERRORS + (Exception,)` passed, and the tuple itself wasn't pinned: taken (exact handler name, tuple pinned). Suggestion 3, scan all of `gdelt.py` for a catch of `ARCHIVE_ERRORS`: taken. A hand-written broad catch elsewhere is not caught; not taken, as it would be a different rule (every broad catch in the module) with no case today. Suggestion 4, attribute reads: noted in the test. Item 2 judged sound.
- **Explainer:** restated it correctly. Taken: the unzip calls named, the trigger defined, the snapshot path, how the copy is made and what "named" means. Not taken: Steps beyond 0 (there is one step), build plan and structure guide (backlog items don't change them).

## Results

- `tests/news/test_gdelt_archive_guard.py`: 11 passed. Full suite: 4215 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean.
- Item 2 stays open on #883 as a watch.

Gatekeeper (PR #886): GO. 4215 passed, 10 skipped, ruff clean; the pinned tuple matches `gdelt.py`; both review blockers are in the test. Notes not taken: the handler check reads only the first handler (a second one is still caught by the handler count); a hand-written broad catch elsewhere in `gdelt.py` (already turned down above).
