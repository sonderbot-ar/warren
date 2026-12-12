# Backlog #837: the migration-head guard reads more shapes

Status: merged (dec.12.2026) as v0.10.134, PR #839, merge `185ac4e`. Branch `backlog-837-migration-guard`. From the gatekeeper's review of PR #836 (backlog #835, `docs/designs/backlog-835-migration-lists.md`).

## Problem

Backlog #835 replaced every hand-written "today's head" in the migration tests (`apply_migrations(conn) == [18, ..., 27]`, `current_schema_version(conn) == 27`) with `versions_after(v)` and `latest_version()`, and added a guard (`hard_coded_heads` in `tests/shared_kernel/test_migration_helpers.py`) that parses every file under `tests/` and fails if the habit comes back. The guard reads only the two shapes the doc named. The gatekeeper found four it misses, none of which exists in the tree today:

1. the real folder passed explicitly: `apply_migrations(conn, MIGRATIONS_DIR) == [...]`;
2. a chained `==` (the guard required exactly one operator): `apply_migrations(conn) == expected == [26, 27]`;
3. `== list(range(18, 28))` or a tuple literal `(26, 27)`;
4. a result stored first: `applied = apply_migrations(conn)` then `assert applied == [26, 27]`.

Each would let a test write today's head by hand again, so the next migration would have to edit it.

## Plan

**Step 0. This doc and its review.** Explainer only: tests only, no number, method or output changes, as for #831 and #835. Exit: review recorded below.

**Step 1. The guard reads all four shapes.** In `tests/shared_kernel/test_migration_helpers.py`:

- *Real folder.* An upgrade of the real folder is `apply_migrations` with one argument, or with a second argument (positional or `migrations_dir=`) that is the name `MIGRATIONS_DIR`, bare or as an attribute (`database.MIGRATIONS_DIR`). Any other folder argument is a made-up folder and keeps its literal, as before.
- *Chains.* A comparison is split into runs of consecutive `==`; every operand in a run is equal to every other if the assert holds, so the run is flagged when it holds an upgrade of the real folder and a literal sequence reaching the head (or `current_schema_version(...)` and the integer head). A `!=` or `<` breaks a run, so `a == b != [27]` is not flagged.
- *Sequences.* A literal sequence reaches the head when it is a list or tuple literal holding the integer head or unpacking (`[*range(18, 28)]`) a sequence that reaches it, or `range(...)` of one to three integer literals, no keywords, a step other than zero (bare, or inside `list(...)` or `tuple(...)`, nested or not) that includes it. Integers may be written as sums, differences or negatives of literals (`27 + 1`). A set literal is not read: `apply_migrations` returns a list, so `== {26, 27}` could never hold. `range(18, head + 1)` with a variable is not a literal and is allowed.
- *A stored result.* Inside one function (or the module), a name bound exactly once, by `name = apply_migrations(...)` on the real folder, is read as that upgrade. A name bound a second time anywhere in the same function is not followed, so a later reassignment can't be misread; a name in another function (a parameter with the same name) is not followed either. This is the narrow form of the data flow the gatekeeper thought might not be worth it: one function, one binding, no flow through calls, attributes or containers.

Any comparison is read, not only one inside an `assert`, and it is reported at the line where the comparison starts. Any operator other than `==` (`!=`, `<`, `>`, `is`, `in`) breaks a run. "One argument" counts positional and keyword arguments alike, as #835's guard did.

Self-check cases: each new banned shape (14 in all) is reported once, on the line where its `assert` starts (the comparison's line in every case); each new allowed shape (a made-up folder with a range or keyword, a range stopping short of the head, a range ending at a variable, `!=`, a chain broken by `!=` or `<`, a reassigned name, a name bound to a made-up folder's upgrade, a parameter in another function) is not. Exit: the guard passes on today's tree; a throwaway edit putting two sites back in new shapes (`test_migration_0023.py` as `apply_migrations(conn, MIGRATIONS_DIR) == list(range(23, 28))`, `tests/news/test_store.py` as a stored result in a chain with a tuple) fails naming both lines (reported in Results, not committed). `pytest -q`, `ruff check .`, `ruff format --check .` green.

No data step: no code under `domains/`, `shared_kernel/` or `webapp/` changes, so no stored number can change.

## Alternatives considered

- **Skip shape 4 (stored result), as the issue allows.** It is the most likely of the four to appear in a real test (a result kept to check two things about it), and the narrow one-binding rule costs about twenty lines with no false positive on today's tree.
- **Full data flow (any assignment chain, through helpers).** Much more code to guard against shapes no one writes; a reviewer would catch them.
- **Evaluate any expression with `ast.literal_eval`.** It does not evaluate `27 + 1` or `range(...)`, and calling `eval` on test source is unsafe; a small evaluator of integer `+` and `-` covers what a hand-written list would use.
- **Ban every literal in an upgrade assertion.** Would ban 0019's `[18]` and the made-up-folder checks, which are facts about one migration, not the head (see #835).

## Files to change

- `tests/shared_kernel/test_migration_helpers.py` (the guard and its self-check cases)
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None. Tests only; no call, field, code, text or number the app reads changes.

## Design review

dec.12.2026, explainer (read only, from the doc and the test file). Restated the plan correctly. Ten points, answered: (1, 2) only a single plain assignment `name = apply_migrations(...)` starts tracking; a name also bound by a loop, `with`, walrus or a second assignment in the same function counts as a second binding and is not followed; a parameter is not a binding of the upgrade and is never followed. Annotated and multi-target assignment are not followed (no test writes them; a reviewer would see them). (3, 4) now said above: any comparison, its own line, any non-`==` operator breaks a run. (5) unary minus, the step, keywords and `list([27])` now said; `[*range(18, 28)]` was a real gap and is now read, with a self-check case; a set literal is allowed with a reason. (6) said: positional and keyword count alike; `*rest` is a second argument that is not `MIGRATIONS_DIR`, so it reads as a made-up folder, accepted (no test writes it). (7) a folder bound to a name first (`folder = MIGRATIONS_DIR`) is read as made-up: accepted, the same trade as shape 4's full data flow. (8) the name matched is the function's own (`apply_migrations`, bare or as an attribute), as in #835; an import alias is not followed, accepted. (9) the self-check fixtures pass 27 as the head so they do not move with each migration; the tree scan uses `latest_version()`. (10) Results and the Exit's file names are filled in.

## Results

dec.12.2026. The guard (`hard_coded_heads` in `tests/shared_kernel/test_migration_helpers.py`) now reads the real folder named explicitly, chains of `==`, list, tuple, unpacked and `range()` sequences, and a result stored once in a name in the same function. Self-check cases: 14 new banned shapes, each found once on its line; 10 new allowed shapes, none found. Throwaway edit, run by hand and not committed: `test_migration_0023.py:12` as `apply_migrations(conn, MIGRATIONS_DIR) == list(range(23, 28))` and `tests/news/test_store.py` as `applied = apply_migrations(conn)` then `assert applied == expected == (9, ..., 27)` make the guard fail naming `tests/shared_kernel/test_migration_0023.py:12` and `tests/news/test_store.py:66`. Today's tree passes. Full suite: 4,085 passed, 10 skipped (4,061 before, plus 24 new self-check cases); `ruff check .` and `ruff format --check .` clean. No code under `domains/`, `shared_kernel/` or `webapp/` changes.

## PR review

dec.12.2026. Gatekeeper GO on PR #839 (full suite 4,085 passed, 10 skipped; ruff clean; only this doc and the guard's test file change). It repeated the two-site throwaway edit (both lines named) and tried more shapes: `self.MIGRATIONS_DIR`, keyword-only arguments, a module-level stored result and a nested function rebinding the name are all handled; `range(0, 10**12)` is not evaluated and does not hang. Not blocking: an index or `max()` over the upgrade, a stored `current_schema_version`, and the walrus are still missed (the walrus is not followed as a first binding either, despite point 1 of the design review naming it only as a second one), filed as #840, low priority.
