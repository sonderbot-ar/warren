# Backlog #846: say when a run's method choices differ from the past forecasts'

Status: merged (dec.13.2026) as v0.10.137, PR #850 (merge `5ce9868`). Branch `backlog-846-choices-differ`. From the #168 design review (PR #844, analyst S5).

## Problem

`run_ranges` (`domains/evaluation/run_ranges.py`) puts the baseline's past misses around any stored run's revenue and EBIT forecast. Those misses come from the monthly baseline runs (`forecast_origins`), each built under the owner's method choices of its day (`domains/analysis/user_assumptions.csv`: `erp_method`, `erp_first_year`, `terminal_growth_method`, `terminal_method`; each run stores them as `source = 'user'` rows, read back by `runs.stored_choices`). A run built under other choices (a different file, or a run older than a choice, `runs.CHOICES_ADDED_LATER`) gets the same range with no word about it, while a what-if gets `path_not_baseline` and other code gets `code_differs`. The pipeline already treats a change of choices as a reason to build a new run (`domains/orchestration/nodes.py:197-199`).

Today no choice reaches quarters 1–4 of revenue or EBIT (the #168 results: terminal growth's fade does not reach year 1), so the note is about provenance, like `code_differs`: the misses were measured on runs made a different way. It is cheap to say, and it keeps saying the right thing if a future choice (a growth method, say) does move the path.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the product lead on *Product impact*. Exit: review recorded below.

**Step 1. The `choices_differ` note.**
- `run_ranges._choices(rows)`, one rule for both sides (analyst B1): a run's choices as `{name: value}` for every name in `math_engine.USER_CHOICES`, from its own `source = 'user'` rows (`UserChoice.from_assumption(row).value`). A missing `terminal_method` row is `gordon_fcff`, the engine's rule for runs made before it existed (`runs.CHOICES_ADDED_LATER`, `dcf.GORDON`), on the run and on every origin alike. Any other missing choice, or a row whose method text does not match the stored-choice pattern (`math_engine._CHOICE_METHOD`), is `None`: "not recorded", never an error, since the range must still be built.
- The run's side: a what-if child is read through its parent, the run built from data (`whatif.revalue` refuses a what-if of a what-if; a child's terminal switch row reads "X: what-if on P: switched…", `whatif.py:578-581`, which is a change, not an owner choice, and never moves quarters 1–4).
- The origins' side: exactly the origins behind the misses the range uses, `{p.origin_id for p in known}` with `known` the pairs filed by the run's date (analyst), each read as its own run (no parent walk), skipping any without a `run_id`.
- Firing (professor, analyst, explainer gap 4): for each name, the note lists it in `differs` when the run's value is `None` or any origin's value differs from the run's. `None` never matches, not even another `None`. Mixed origins fire: a run matching most origins still gets the note, and the counts say how many differ.
- Params: `run_choices` (`{name: value}`, every name), `n_origins` (int), `differs` (sorted by name): `{name, run, origins}`, `origins` a list of `{value, n}` sorted by value with `None` last (product lead). English text: "the run was made under other method choices than the past forecasts whose misses build this range (NAME: the run's VALUE, theirs VALUE (n), …; …); the range measures those forecasts, not this run's method", with "not recorded" for `None`.
- The closed set the app translates (product lead), today: `erp_method` (`historical_geometric`), `erp_first_year` (a four-digit year, not an enum), `terminal_growth_method` (`risk_free`), `terminal_method` (`value_driver_ronic_wacc`, or `gordon_fcff` for a run made before that choice), and `None` on any of them, "not recorded". A new name or value comes with a `docs/team-sync.md` entry.
- After `code_differs`, before `path_not_baseline`. `coded.RANGE_NOTE_CODES` gains `choices_differ`.
Tests (`tests/evaluation/test_run_ranges_846.py`): no origin known by the date, no note; origins with the run's own choices, no note; an earlier origin with another `erp_first_year` fires with the counts; an origin dated before the run whose miss was filed after it does not count; a run and an origin both without `terminal_method` match as `gordon_fcff`, and a run with it against that origin fires; an unreadable row is `None` on both sides and still fires; a what-if child reads its parent's choices; the catalogue holds the code. The plain-output golden files (`tests/evaluation/test_golden_plain.py`) are not regenerated: their hand-made runs now store the owner's choices, as every real run has since v0.5.1.
Exit: tests green; on the restored snapshot, the newest run of each company gives no `choices_differ`, and a run whose rows are edited on a copy to another `erp_first_year` gets the note.

**Results** (dec.13.2026, snapshot of dec.10.2026): all 2,764 stored root runs, every company and date, get no `choices_differ` (each reads its own known origins; 0.04 s per run after the first). On a copy, Walmart's run of 2026-10-30 with `erp_first_year` set to 1995 gets the note: `differs` = erp_first_year, the run's 1995, theirs 1989 (719 origins). The bands and track record are untouched: the code only adds a note.

## Alternatives considered

- **Fire only when the run matches no origin's choices** (the first draft). Silent on a run that matches a few origins while most differ (professor, analyst); replaced by per-name counts.
- **Fire only when a choice reaches the forecast path.** Truer to what the range measures, but it needs a map from choice to path that no code keeps today, and would stay silent on every run until a path choice exists. `code_differs` sets the precedent: say the provenance differs and let the app decide how loud to be.
- **A hash of the choices** (as the concept map's). Cheaper to compare but tells the student nothing; the names and values are a handful of short strings.
- **Read today's `user_assumptions.csv`** for the origins. Wrong: an origin's choices are its own rows (#11, v0.5.1).

## Files to change

`domains/evaluation/run_ranges.py`, `domains/analysis/coded.py`, `tests/evaluation/test_run_ranges_846.py` (new), `tests/evaluation/test_golden_plain.py` (fixture only), this doc, `docs/versions.md`, `docs/build-plan.md` (none: backlog items have no row), `docs/team-sync.md`.

## Product impact

Serves Q5 (how sure is this forecast; the "Hoy" line of the brief, product lead) in `docs/product/brief.md`: the answer screen's range notes gain one code. Adds `choices_differ` (params `run_choices`, `n_origins`, `differs[]` of `{name, run, origins: [{value, n}]}`) to `RunRanges.notes`; nothing renamed or removed. The app needs one Spanish sentence for it; choice names and values are engine ids (`erp_first_year`, `value_driver_ronic_wacc`) the app translates them (the closed set is in Step 1); `None` means only "no registrada". No stored run today should carry it.

## Design review

PR review (dec.13.2026): gatekeeper GO; the golden fixture change judged a fix, not a weakening (no file regenerated, no assertion relaxed).

dec.13.2026: explainer, analyst, professor, and the product lead on *Product impact*. Professor GO; analyst NO-GO on one blocker, fixed; product lead: accept with two changes, both made.

- Analyst B1 (blocker): the `gordon_fcff` default was stated for the run only. Accepted: one function reads both sides, with a test of an origin without the row.
- Analyst: the origins read were those dated before the run, not those whose misses the range uses. Accepted: the origins behind `known`. `code_differs` has the same gap; filed to the backlog (#849).
- Analyst and professor: mixed origins stayed silent; `None` matched `None`. Accepted: per-name counts, and `None` never matches.
- Analyst: the alternatives called the terminal switch "its own note". Fixed: it is a change that never moves quarters 1–4.
- Product lead: cite Q5, not Q6; list the closed set of names and values; `origins` as `{value, n}`. Accepted, all three.
- Explainer gaps 1–8 are answered by the rewritten Step 1 (the fingerprint is the `{name: value}` dict; "the run's date" is `runs.as_of`).
