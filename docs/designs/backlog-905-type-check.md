# Backlog #905: a static type check in CI (mypy, scoped)

Status: in progress (dec.17.2026). Branch `backlog-905-type-check`. From the scout run of dec.16.2026 (#905, mypy; #906, ty, closed and folded in), both judged GO on paper by the analyst and the gatekeeper.

## Problem

CI runs `ruff check`, `ruff format --check` and `pytest`. Nothing reads the type annotations Warren already writes (about 85% of functions in `domains/` are annotated, per the #905 analyst), so a call that passes `None` where an `int` is expected, a `str` where a `Literal` is expected, or reads an attribute a class does not have, is caught only if a test happens to walk that line.

The #905 review set the conditions: an exact pin; start scoped to `shared_kernel/` and `domains/llm/`; the pydantic plugin if mypy; `sqlite3.Row` and pandas stay `Any` (no stub hunt); a new CI step after `ruff format --check`, weakening nothing. It left one choice to this design: mypy or ty, using the gatekeeper's test (run each on `shared_kernel/schemas.py`).

The analyst also said, and this design repeats it: the check's catch rate on Warren's *past* bugs is about zero (#495, #513 at `sqlite3.Row`/pandas boundaries, #772 a numpy dtype). It is justified on future code, not as a fix for past bugs.

## Measurement (dec.17.2026, Python 3.11.18, every pinned dependency installed)

| Check | `shared_kernel/schemas.py` | `shared_kernel/` + `domains/llm/` (their own errors) | whole first-party code |
|---|---|---|---|
| mypy 2.5.0, defaults | 0 | 29 in 8 files (168 counting the modules they import) | 489 in 55 files |
| mypy 2.5.0, pydantic plugin | 0 | 26 in 7 files | — |
| mypy 2.5.0, pydantic plugin, `check_untyped_defs` | 0 | 27 in 7 files | — |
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
4. Fix the findings without changing what any code computes. Each fix is a type the code already obeyed, written down:
   - `calls.Result` becomes generic in its model (`Result[M]`, `structured_call(..., model_cls: type[M]) -> Result[M]`), so `result.value` is an `EventClassification`, `ShockProposalSet` or `HeadlineChecks`, not a bare `BaseModel` (4 findings).
   - A new `shared_kernel.database.inserted_id(cursor, what) -> int` returns `cursor.lastrowid` and raises `MissingRow` if it is `None` (it never is after an `INSERT` on a rowid table, so no output changes); the two `return cur.lastrowid` in `extract.py` (and the others in the scope, if any) use it (2 findings).
   - `variant` values coming from the command line are typed `Variant` (`Literal["named", "masked"]`) where `_variants` builds them (2).
   - `review._shock`'s `source` is typed with `Shock`'s own `Literal`; `review_set` narrows `ask` after its existing "a manual review needs a way to ask" check; `detail` is narrowed to a dict before `.items()` (an edit's detail is the changes dict) (3).
   - `propose.driver_history`: a revenue fact with no fiscal year or a period that is not `Q1`–`Q4` raises `ValueError` naming the fact, where before it raised a bare `TypeError` on `None[1]` (quarterly first-reported facts always carry both today; 2 findings, plus 1 on the `by_key` lookup's key type).
   - `client.AnthropicClient.call`: the request is built with the SDK's own parameter types (`MessageParam`, `ToolParam`, `ToolChoiceAutoParam`, `OutputConfigParam`), and `config.model_effort` returns the effort `Literal` the SDK takes, checked against the SDK's list when the config loads (1).
   - `snapshot._Chain._f` typed `BinaryIO | None` (3); empty lists and a `Counter` annotated (8); the dry run keeps its `DryRunClient` in its own variable instead of reusing `client` (2).

Tests: `tests/shared_kernel/test_type_check.py` pins the configuration so it cannot be weakened quietly: the `[tool.mypy]` scope includes both directories, the pydantic plugin and `check_untyped_defs` are on, there is no `ignore_errors` and no `# type: ignore` in the scope, `mypy` is pinned in `requirements.txt`, and the workflow runs `mypy` after `ruff format --check` and before pytest. Unit tests for `inserted_id` (returns the id; raises `MissingRow` on `None`) and for `driver_history`'s named error on a fact with no period. Exit: `mypy` reports 0 errors; the full suite and ruff pass; no stored number, run or output changes.

**Later, not this item.** Widening the scope one domain at a time (489 errors over the whole code today), each as its own backlog item, is filed when this merges. `--strict` and stubs for `requests`, `yfinance` and pandas are out of scope (the #905 condition).

## Alternatives considered

- **ty 1.4.0.** No dependencies, same vendor as ruff, faster. Rejected for the two reasons in *Choice*; it stays the fallback if mypy's pins become a burden.
- **Both.** Two checkers disagreeing on the same line (the `LiteralString` cases) is cost with no gain; the #905 review said at most one.
- **The whole code at once.** 489 findings in one PR would be a rewrite in a type-check costume and hard to review; the scope grows by domain instead.
- **A pytest test that runs mypy.** It would add about 20 seconds to every local test run and duplicate the CI step; the test pins the configuration instead and CI runs the check.
- **`# type: ignore` on the SDK call.** Faster, but the SDK's types are exactly what the check is for (the effort value is a `Literal` on the API's side).

## Files to change

`requirements.txt`, `pyproject.toml`, `.github/workflows/tests.yml`; `shared_kernel/database.py`, `shared_kernel/snapshot.py`, `shared_kernel/config.py`; `domains/llm/calls.py`, `client.py`, `extract.py`, `propose.py`, `review.py`, `headlines.py`, `__main__.py`; `tests/shared_kernel/test_type_check.py` and unit tests beside the changed modules; `CLAUDE.md`, `README.md`, the run-track and goldfish-review skills and the gatekeeper and test-writer agents (the commands to run before a push gain `mypy`); this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

`docs/structure-guide.md` (Decision 10's safety net, "CI (ruff and pytest)") is not edited: adding a check does not change the decision, and its wording is the owner's. The desk entry says the CI now runs a third check.

## Product impact

None. No call, field, code, text or number the app reads changes. `webapp/` is outside the first scope; when the scope grows to it, the front-end team is told in `docs/team-sync.md` first.

## Review

(to come)
