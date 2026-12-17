# Backlog #905: a static type check in CI (mypy, scoped)

Status: merged (dec.17.2026) as v0.10.157, PR #916, merge `c38c1a2`. Branch `backlog-905-type-check`. From the scout run of dec.16.2026 (#905, mypy; #906, ty, closed and folded in), both judged GO on paper by the analyst and the gatekeeper.

## Problem

CI runs `ruff check`, `ruff format --check` and `pytest`. Nothing reads the type annotations Warren already writes (about 85% of functions in `domains/` are annotated, per the #905 analyst), so a call that passes `None` where an `int` is expected, a `str` where a `Literal` is expected, or reads an attribute a class does not have, is caught only if a test happens to walk that line.

The #905 review set the conditions: an exact pin; start scoped to `shared_kernel/` and `domains/llm/`; the pydantic plugin if mypy; `sqlite3.Row` and pandas stay `Any` (no stub hunt); a new CI step after `ruff format --check`, weakening nothing. It left one choice to this design: mypy or ty, using the gatekeeper's test (run each on `shared_kernel/schemas.py`).

The analyst also said, and this design repeats it: the check's catch rate on Warren's *past* bugs is about zero (#495, #513 at `sqlite3.Row`/pandas boundaries, #772 a numpy dtype). That is not luck: this configuration keeps `sqlite3.Row`, pandas and numpy values as `Any`, so it cannot see that class of bug at all. It is justified on future code (pydantic and dataclass signatures, `| None` returns), not as a fix for past bugs. Studies put the share of defects a checker like mypy could have prevented at about 15% (Khan et al. 2022, IEEE TSE, 210 Python projects; Gao, Bird and Barr 2017, ICSE, for JavaScript), with mishandled `None` a leading cause.

## Measurement (dec.17.2026, Python 3.11.18, every pinned dependency installed)

| Check | `shared_kernel/schemas.py` | `shared_kernel/` + `domains/llm/` (their own errors) | whole first-party code |
|---|---|---|---|
| mypy 2.5.0, defaults | 0 | 29 in 8 files (168 counting the modules they import) | 489 in 55 files |
| mypy 2.5.0, pydantic plugin | 0 | 26 in 7 files | — |
| mypy 2.5.0, pydantic plugin, `check_untyped_defs`, `follow_imports = "silent"` (the Step 1 configuration) | 0 | 27 in 7 files | — |
| ty 1.4.0 | 0 | 19 | 464 |

Both pass the gatekeeper's test (0 on `schemas.py`), so the test does not decide. The scoped findings overlap: every ty finding is in mypy's list except two `LiteralString` cases in `cluster_check.py` that are ty's own stricter reading, and mypy finds the unannotated empty lists and the `None`-typed file handle that ty infers past.

## Choice: mypy 2.5.0

- **The pydantic plugin.** Warren's LLM answers, schemas and assumptions are pydantic models; mypy's plugin (https://docs.pydantic.dev/latest/integrations/mypy/) reads their constructors' field types. ty has no plugin.
- **Stable error set.** ty's FAQ says minor releases may add new errors, so a pinned ty is safe but every upgrade may turn CI red for reasons unrelated to the change. mypy is the reference checker with a long release record.
- **The cost.** Five dependencies to pin (ty has none), and 2.5.0 was uploaded one day before this design (the gatekeeper's caution). Mitigation: an exact pin, and every dependency pinned too.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The check, its pins, and the 27 findings fixed (one commit).**

1. `requirements.txt`: `mypy==2.5.0` and its dependencies `mypy-extensions==1.2.0`, `pathspec==1.1.1`, `librt==0.17.0`, `ast-serialize==0.13.1`, `typing-extensions==4.16.0` (as `execnet` is pinned beside `pytest-xdist`).
2. `pyproject.toml`, `[tool.mypy]`: `files = ["shared_kernel", "domains/llm"]`, `python_version = "3.11"`, `plugins = ["pydantic.mypy"]`, `check_untyped_defs = true` (so unannotated helpers are read too; one more finding), `follow_imports = "silent"` (modules outside the scope are read for their types but their own errors are not reported yet). No `ignore_errors`, no `# type: ignore` in the scope.
3. `.github/workflows/tests.yml`: `- run: mypy` after `ruff format --check .`, before pytest.
4. Fix the 27 findings. Most are types the code already obeyed, written down; three are behaviour changes on inputs Warren never sees today, each now a named error instead of a bare one or a silent wrong read (marked **behaviour**). No number changes.
   - `calls.Result` becomes generic in its model (`Result[M]`, `structured_call(..., model_cls: type[M]) -> Result[M]`), so `result.value` is an `EventClassification`, `ShockProposalSet` or `HeadlineChecks`, not a bare `BaseModel` (4 findings: `extract.py` 233 and 359, `propose.py` 335, `headlines.py` 84).
   - **Behaviour:** a new `shared_kernel.database.inserted_id(cursor, what) -> int` returns `cursor.lastrowid` and raises `MissingRow` (the #907 error) if it is `None`, which it never is after an `INSERT` on a rowid table. The two `return cur.lastrowid` in `extract.py` use it (2 findings), and so do the three sites mypy does not flag because their functions are untyped or return `int | None` (`calls._record`, the two in `propose.propose_case`), so every id the scope stores is an `int`.
   - `Variant` is the one in `domains/llm/extract.py` (`orchestration/state.py`'s is untouched, outside the scope). `extract.VARIANTS` and `classify_case`'s `variants` are typed with it, and `__main__._variants` builds values of it from `--variant` (argparse already limits the choices; the result is the same tuple) (2).
   - `review.review_set`: `ask` is narrowed by setting it to a new `_approve` for an auto review and raising the existing "a manual review needs a way to ask" with an `if`, not an `assert`, so it holds under `python -O` (1). **Behaviour:** an edit's `detail` is `(detail or {})` as before, so an empty string still reads as no change and fails "an edit changes one of"; any other non-dict now raises `ValueError` naming it, where a non-empty string raised a bare `AttributeError` (1). `_shock`'s `source` needed no change once the plugin read `Shock` (counted out by the plugin, row two of the table).
   - **Behaviour:** `propose.driver_history` builds each revenue quarter's key with a new `_quarter(fact)`, which raises `ValueError` naming the fact when its year is `None` or its period is not `Q1`–`Q4`. Before, `H1` or `M9` silently read as quarter 1 or 9, `FY` raised `ValueError` on `int("Y")`, and `None` raised a bare `TypeError`. The key is built outside the `try` that turns a missing quarter into a gap, so the error reaches the caller instead of shortening the history behind σ. Quarterly facts carry only `Q1`–`Q4` (`domains/fundamentals/facts.py`, `_quarterly`), so no stored run changes (2: the list's type and the `None` index). `by_key` is annotated `dict[tuple, Fact]`, the type `actuals.first_reported` takes (1).
   - `client.AnthropicClient.call` (1): `config.NodeModel.effort` and `model_effort` are typed `Effort = Literal["low", "medium", "high"]`, a subset of the SDK's `OutputConfigParam` effort values; with that, the whole request type-checks against the SDK's overloads. Nothing is checked at run time and `config.py` still does not import the SDK (the analyst's change 1: a load-time check would have imported it everywhere).
   - `snapshot._Chain._f` typed `io.BufferedReader | None` (3); seven empty lists and a `Counter` annotated (8: `extract.py` 99 ×2, 335; `propose.py` 108, 135 ×3; `__main__.py` 135), plus the unflagged set beside the first two; the dry run keeps its `DryRunClient` in its own variable `dry` instead of reusing `client` (2).

   Count: 4 + 2 + 2 + 2 + 3 + 1 + 3 + 8 + 2 = 27. Three findings of the default run (`review._shock`'s `source`, `scales.py`'s `driver` ×2) go away with the pydantic plugin alone, and `check_untyped_defs` adds one (`__main__.py` 135): 29 − 3 + 1 = 27.

Tests: `tests/shared_kernel/test_type_check.py` reads `pyproject.toml` with `tomllib` and the workflow as text, and pins the configuration so it cannot be weakened quietly: the `[tool.mypy]` scope includes both directories, the pydantic plugin and `check_untyped_defs` are on, there is no `ignore_errors`, `disable_error_code`, `overrides` or `exclude`, no `# type: ignore` and no inline `mypy:` option in the scope, `mypy` is pinned in `requirements.txt`, and the workflow runs `mypy` after `ruff format --check` and before pytest. `tests/shared_kernel/test_database.py`: `inserted_id` returns the id and raises `MissingRow` on `None`. `tests/llm/test_propose.py`: `driver_history` itself (not the helper) raises the named error for a revenue fact with period `H1`, `M9`, `None` or year `None` (all four fail on the old code). `tests/llm/test_review.py`: an edit with detail `""` fails "an edit changes", with `"lower"` fails by name (fails on the old code), both rolled back; a manual review with no `ask` is refused. Exit: `mypy` reports 0 errors; the full suite and ruff pass; no stored number, run or output changes.

**What the configuration test does not catch (named limits).** It allows only five keys in `[tool.mypy]`, refuses `mypy.ini`, `.mypy.ini` and a `[mypy` section in `setup.cfg`, any `# type: ignore` or `# mypy:` comment and `no_type_check` in the scope, `continue-on-error` anywhere in the workflow and any key beside `run` on the mypy step. It does not read code for escape hatches the type system itself offers: `typing.cast`, an `Any` annotation, or code under `if TYPE_CHECKING:`. Those are visible in a diff and left to review.

**A red check from elsewhere.** `follow_imports = "silent"` still reads the types of modules outside the scope, so a PR that changes, say, `Fact.fiscal_period` in `domains/fundamentals/` can turn mypy red in `domains/llm/` without touching it. That is the check working; the `pyproject.toml` comment says so.

**Later, not this item.** Widening the scope one domain at a time (489 errors over the whole code today), each as its own backlog item, is filed when this merges. `--strict` and stubs for `requests`, `yfinance` and pandas are out of scope (the #905 condition).

## Alternatives considered

- **ty 1.4.0.** No dependencies, same vendor as ruff, faster. Rejected for the two reasons in *Choice*; it stays the fallback if mypy's pins become a burden.
- **Both.** Two checkers disagreeing on the same line (the `LiteralString` cases) is cost with no gain; the #905 review said at most one.
- **The whole code at once.** 489 findings in one PR would be a rewrite in a type-check costume and hard to review; the scope grows by domain instead.
- **A pytest test that runs mypy.** It would add about 20 seconds to every local test run and duplicate the CI step; the test pins the configuration instead and CI runs the check.
- **`# type: ignore` on the SDK call.** Faster, but the SDK's types are exactly what the check is for (the effort value is a `Literal` on the API's side).

## Files to change

`requirements.txt` (the six pins; `typing-extensions` is new there and shared with pydantic, anthropic and anyio, said beside it), `pyproject.toml`, `.github/workflows/tests.yml` (CI runs Python 3.11, as measured); `shared_kernel/database.py`, `shared_kernel/snapshot.py`, `shared_kernel/config.py`; `domains/llm/calls.py`, `extract.py`, `propose.py`, `review.py`, `__main__.py`; `domains/analysis/reading_rules.md` (a fingerprint row, version stays 19: `inserted_id` and the `Effort` type touch no read); `tests/shared_kernel/test_type_check.py`, `test_database.py`, `tests/llm/test_propose.py`, `test_review.py`; `CLAUDE.md`, `README.md`, the run-track and goldfish-review skills and the gatekeeper and test-writer agents (the commands to run before a push gain `mypy`); this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

`docs/structure-guide.md` (Decision 10's safety net, "CI (ruff and pytest)") is not edited: adding a check does not change the decision, and its wording is the owner's. The desk entry says the CI now runs a third check.

## Product impact

None. No call, field, code, text or number the app reads changes. `webapp/` is outside the first scope; when the scope grows to it, the front-end team is told in `docs/team-sync.md` first.

## Review

dec.17.2026, Step 0.

- **Analyst: GO with changes.** Reproduced 27 errors with the Step 1 configuration; the six pins resolve all 87 packages with `uv pip compile --python-version 3.11` and mypy, librt and ast-serialize are MIT; a cold run takes 10.9 s and is deterministic (no cache in CI); `follow_imports = "normal"` would report 163 (other domains' own), so silent is right for this scope; `MissingRow` is caught nowhere. Taken: change 1, no SDK import or load-time check in `config.py`, a local `Effort` literal instead (it also cleared the SDK call's finding with no SDK parameter types); change 2, the doc now says `H1`/`M9` read silently as quarters 1 and 9 and `FY` raised `ValueError`, and the test calls `driver_history` itself; change 3, how `detail` is narrowed, both string cases tested, `if` not `assert` for `ask`. Ideas taken: a red check from elsewhere (Plan), `typing-extensions` marked as a shared pin, every `lastrowid` site named. No real-company check was possible (no `data/` in the review's sandbox); nothing here reads company data differently.
- **Professor: GO with changes.** Scoped, gradual adoption is the standard way (PEP 484; mypy's "existing codebase" guide, cited from memory); the catch-rate honesty matches Khan et al. 2022 and Gao et al. 2017 (about 15%). Taken: say outright that `Row`, pandas and numpy stay `Any` (Problem); reconcile the counts (Step 1); name the three behaviour changes (Step 1, **behaviour**). The load-time check it asked to separate was dropped instead (analyst change 1).
- **Explainer:** 12 points. Fixed: the counts (1); which `lastrowid` sites (2); `inserted_id` reuses `MissingRow` from #907 (3); which `Variant` (4); `Result`'s callers, four sites named (5); how "no output changes" was checked and the `by_key` type (6); no load-time check (7); the measured configuration is Step 1's (9); `typing-extensions` and CI's Python (10); how the config test reads files and which test files (11); this section (12). Answered: `_f` is `None` between parts, and only its annotation changes (8).
- **Front-end lead:** not asked; *Product impact* is none and no file under `webapp/` or `docs/product/` changes.

## Gatekeeper

dec.17.2026, PR #916.

- **Round 1 (head `4b2c7eb`): NO-GO.** Checks clean (4441 passed, mypy clean on a cold run); the diff matches the design; the three behaviour changes are the only ones; the reading-rules row is honest (`418487d2bd47` comes back when `shared_kernel/` is reset). Blocker: the configuration test let the check be weakened five ways (a `mypy.ini`, `#type:ignore` without a space, `follow_imports = "skip"`, `@no_type_check`, `continue-on-error`). Fixed in `eda8093`, each tried on a scratch copy and caught.
- **Round 2 (head `eda8093`): NO-GO.** The five are caught. Blocker: a deny-list of keys missed `strict_optional = false` (which hid a planted `int | None` bug), `implicit_optional` and `allow_untyped_globals`. Fixed: `[tool.mypy]` may hold only the five keys of Step 1 (an allow-list; a new key, even a stricter one, is added on purpose). Also taken: the mypy step may hold no key besides `run` (a `shell:` key could have replaced the command); `cast`, `Any` and `TYPE_CHECKING` are named limits (Plan).
- **Round 3 (head `dffe1ca`): GO.** CI green on `dffe1ca` and on the first head (so CI's install and mypy step work); 4444 passed, 10 skipped; ruff and mypy clean; the allow-list matches the five keys and catches `strict_optional`, `overrides` and `exclude`. Not a blocker: a `.pyi` stub beside a module in the scope hides its errors (tried: a planted error vanished); taken before merge, the test now refuses any `.pyi` in the scope.

One thing the check itself did not catch while building: putting `VARIANTS: tuple[Variant, ...]` above the line that defines `Variant` passed mypy and failed on import. The tests caught it. A type checker is a second net, not the first.
