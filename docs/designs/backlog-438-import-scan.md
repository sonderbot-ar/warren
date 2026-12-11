# Backlog #438: the day-end import scan, three gaps

Status: merged (dec.11.2026) as v0.10.126, PR #819, merge `a9628fd`. Branch `backlog-438-import-scan`. From the gatekeeper's review of PR #437 (backlog #136, GO).

## Problem

Every date cut-off in Warren ends when the case day ends in New York. That rule lives in one place, `shared_kernel/calendar.py` (`known_by` and `CASE_TZ`). `tests/shared_kernel/test_calendar.py::test_every_module_takes_the_day_end_rule_from_the_kernel` reads every first-party file (`main.py`, `domains/`, `shared_kernel/`, `webapp/`) and fails if a module takes either name from anywhere else, so a stale copy of the rule (the news adapter once re-exported it, #119) cannot come back. The #437 gatekeeper found three ways past the scan. None happens in the code today:

1. **A star import is missed.** `from domains.news.gdelt import *` brings `known_by` in (gdelt imports it at module level, `domains/news/gdelt.py:27`, and sets no `__all__`; a star import binds a module's `__all__` if it has one, otherwise every name without a leading underscore), but the scan only matches names written out.
2. **A rebound name passes.** The scan gathers the names bound to the kernel per file (`_kernel_names`), so `from shared_kernel import calendar` followed by `from domains.news import gdelt as calendar` still counts `calendar.known_by(d)` as the kernel's.
3. **A relative import is misread.** The scan reads `node.module` and ignores `node.level`, so `from .calendar import known_by` inside `shared_kernel/` would be flagged by mistake, and `from . import calendar` there would not count as the kernel. No first-party module uses a relative import today (checked with `grep`).

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The scan.** In `tests/shared_kernel/test_calendar.py`:

- **Relative imports resolved.** A new `_module(node, where)` turns `from .x import y` into an absolute module name from the file's path (`shared_kernel/snapshot.py` is in package `shared_kernel`; an `__init__.py` is in its own folder's package). A relative import that climbs above the top package, or sits in a file with no package, resolves to nothing and is treated as not the kernel. Every check (the `from` check, `_kernel_imports`, the kernel bindings) uses it.
- **Bindings, not names.** A new `_bindings(tree, where)` maps each name the module binds to what it points at: an import gives the dotted module or object (`import a.b` binds `a` to `a`; `import a.b as n` binds `n` to `a.b`; `from m import x as n` binds `n` to `m.x`); any other binding (every form the execution model lists: an assignment, `:=`, a `del`, a loop, `with` or comprehension target, a `def` or `class`, a function or lambda argument, an `except` name, a match capture, a type parameter) points at something unknown. A dotted use such as `cal.known_by` is the kernel's only when its first name has exactly one distinct target in the whole file and that target, with the rest of the dots, is `shared_kernel.calendar`. A name bound to the kernel and to anything else, anywhere in the file, is ambiguous, so its rule uses are flagged. This is stricter than tracking order (it ignores scopes) and cannot be fooled by an import inside a function; the cost is a false flag if a module reuses a kernel alias as a local name, which the real-code test would show at once. A name never bound stays as written, so `shared_kernel.calendar.known_by` written in full is the kernel's and `x.known_by` with no `x` bound is flagged. The rule covers attribute uses and `getattr(name, "known_by")` alike. A static scan cannot see a name read by string: `globals()[...]`, `vars(m)[...]`, `m.__dict__[...]`, `operator.attrgetter`, `setattr` or `importlib.import_module` (the gatekeeper confirmed the middle three slip past, as before).
- **Star imports flagged.** Any `from m import *` where `m` is not `shared_kernel.calendar` is flagged, whatever `m` is: a star import brings in whatever the module happens to import, so a list of "modules that define the rule" would go stale. No first-party module uses one today.

Tests: the gatekeeper's three cases as new rows in `test_the_scan_catches_a_borrowed_rule` (`from domains.news.gdelt import *`; the rebinding in either order; an assignment `calendar = gdelt`); relative imports checked with a file path (`from .calendar import known_by` and `from . import calendar` then `calendar.known_by(d)` pass in `shared_kernel/x.py` and `shared_kernel/sub/__init__.py` with `..`; the same lines fail in `domains/news/x.py`; a relative import from a top-level file fails); kernel cases kept (`from shared_kernel.calendar import *` passes). The real-code test still passes and still sees at least one kernel import. Exit: each new case fails on the old scan and passes on the new one (checked by running the new rows against the old functions); `pytest -q`, `ruff check .`, `ruff format --check .` green.

No data step: no code under `domains/`, `shared_kernel/` or `webapp/` changes, so no stored number can change.

## Alternatives considered

- **Track bindings in order (the gatekeeper's first idea).** Python's scoping (a function body, a later `global`, an import inside an `if`) makes "the binding in force at this line" hard to read from a syntax tree; a wrong reading passes a real borrow. The whole-file rule above is simpler and only errs on the strict side.
- **Flag star imports only from modules that define or import the rule.** Needs the scan to read the imported module and stays right only while that module does not change. Flagging every non-kernel star import is simpler and costs nothing today.
- **Use a linter rule (ruff's `F403`, star imports).** It would flag star imports but not the other two gaps, and is a project-wide setting change; the scan is the rule's own test and should stand alone.

## Files to change

- `tests/shared_kernel/test_calendar.py`
- this doc, then `docs/versions.md`, `docs/team-sync.md` and the issue on merge

## Product impact

None. Tests only; no call, field, code, text or number the app reads changes. The scan covers `webapp/` as before, so the app may not take the day-end rule from anywhere but the kernel, now including by a star import or a reused name.

## Design review

dec.11.2026. *Analyst*: GO. An AST pass over the 128 scanned files found no star or relative import and no dotted rule use (all 26 kernel users write `from shared_kernel.calendar import ...`, e.g. `domains/news/gdelt.py:27`, `webapp/app.py:29`), so the stricter rule cannot false-flag today; the name `calendar` is reused only as the standard library module (`domains/cases/grid.py:21`) and as an argument in `domains/fundamentals/ingest.py`, with no rule use. Ideas taken: count *distinct* targets, so the same kernel import inside two functions (the `domains/evaluation/__main__.py:72, :209` pattern) is not ambiguous, with a passing row; define a binding as every `Name` in store context plus the other forms; keep the old-versus-new run as the exit check, since no real code uses the dotted path. *Professor*: SOUND. Suggestions taken: gap 1 holds because gdelt has no `__all__` (said above); the binding list is now the execution model's full list, with a `:=` row; the doc names what a static scan cannot see. *Explainer*: eleven guesses, answered above or here: `where` is the file's path from the repo root (`x.py` in the old rows, a file with no package); `_kernel_names` is replaced by `_bindings`; a relative import that climbs too high counts as not the kernel, so it is flagged; a relative star import is checked by its resolved module; `from shared_kernel import *` is flagged and no star import counts toward `_kernel_imports`; in the rebinding rows the flagged line is the rule's use; the old-versus-new check is run by hand and reported in Results.

## Results

dec.11.2026. `tests/shared_kernel/test_calendar.py`: `_kernel_names` replaced by `_package`, `_module`, `_bindings` and `_resolved`; ten new rows that must be caught, four that must pass, and a new test of twelve relative-import cases by file path. Run against the old scan, all ten new caught rows passed it (the gaps were real) and five of the twelve relative cases gave the wrong answer (four kernel imports flagged by mistake, `from .gdelt import *` missed). The real-code scan still passes and still sees kernel imports. Full suite: 4,025 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean. No code under `domains/`, `shared_kernel/` or `webapp/` changes, so no stored number can change.

## PR review

dec.11.2026. Gatekeeper GO on PR #819 (52 passed in the file, 4,025 passed and 10 skipped in the suite; ruff clean; every old row kept; about twenty mutations of its own caught or passed correctly, and a star import appended to a real module failed the real-code test). No blockers. Ideas: reads by string (`vars`, `__dict__`, `attrgetter`) slip past as before, now listed above; the status line is updated on merge; an "ambiguous name" message if the scope-blind rule ever fires (left as is: no real code does it). After the GO, CI on Python 3.11 failed because `ast.TypeVar` exists only from 3.12; the type-parameter binding now reads those classes only where Python has them (checked on 3.11 by hand: the real-code scan clean, a reassigned alias caught), and CI went green.
