# Backlog #849: the "other code" note reads only the forecasts the range uses

Status: merged (dec.13.2026) as v0.10.138, PR #853 (merge `920bee1`). Branch `backlog-849-code-differs-known`. From the #846 design review (analyst).

## Problem

`run_ranges` (`domains/evaluation/run_ranges.py`) adds the note `code_differs` when a run was made with a code version that none of the past forecasts behind its range used. It decides which past forecasts count with its own query: every ok origin dated before the run (`forecast_origins.as_of < on`). The range itself uses only the misses filed by the run's date (`known`, the pairs with `filed_at <= on`). An origin dated a month before the run has no miss filed yet, so it adds nothing to the range, but it still counts for the note: if it shares the run's code version, the note stays silent even when every origin that does build the range was made with other code. The reverse also happens: an origin that builds nothing can name a version in the note's list. #846's `choices_differ` already reads exactly the origins behind `known`; the two notes should read the same set.

`track_record` (`domains/evaluation/track_record.py`) has the same shape: its `code_differs` ("the past forecasts were made with more than one code version") reads every ok origin of the company dated before the date, while its rows come only from origins whose revenue and EBIT misses were both filed by then (`_group_rows`).

## Plan

**Step 0. This doc and its review.** Explainer and analyst (a provenance note, no method or number change, as for #837 the professor is not needed); the product lead on *Product impact*. Exit: review recorded below.

**Step 1. Both notes read the origins behind what they show.**
- `run_ranges`: one helper, `known_origin_ids(known)` = `{p.origin_id for p in known}`, used by both `code_differs` and `choices_differ`. `known` is every company's pairs filed by the run's date, so the note stays cross-company, as the pooled range is; a pair needs both items ok and counts from the later filing (`ranges.load_pairs`). The versions are those of the ok origins in that set (`code_versions`, queried in chunks of 500, replacing the old unchunked date query); `choices_note` reads the same set through the same chunked reader and still skips an origin with no `run_id`. The set is an upper bound: it holds origins whose misses sit at a horizon the run does not have, or in a pool too thin to build a range, exactly as `choices_differ` reads (analyst). No origin in the set: no note. The note's text and params are unchanged. A what-if still compares its own code version (its numbers come from its own code); a simulation (`sim_id`) reads the same `known`.
- `track_record`: the versions are those of the origins in `_group_rows(conn, ticker, as_of)` (`record_code_versions`), every origin behind a row (not only each row's first origin, since `n_origins` and `share_by_origin` count the repeats too), warm-up origins before 2021 included, as the rows include them. A row needs both items filed by the date, the same rule as a pair. The note stays per company: it speaks of the company's past forecasts, not of the pooled ranges in the record (analyst, filed as #852). The note's text and params are unchanged.

Tests: in `tests/evaluation/test_run_ranges.py`, the two existing `code_differs` tests give their earlier origin a miss (revenue and EBIT, horizon 1, status ok) filed before the run's date (with no miss it builds nothing, so under the new rule it rightly says nothing; the assertions are unchanged). New: an origin dated before the run whose only miss is filed after the run's date neither hides the note (it shares the run's version) nor joins `origins_code_versions`, also on the simulation path; an origin with no miss at all and another version does not fire the note; an origin whose revenue is filed by the run's date but EBIT after it does not count; another company's origin in the pool does count. In `tests/evaluation/test_track_record.py`: an origin dated before the date whose misses are filed after it, and one with only its revenue filed by then, add no version (one left: no note); a later date lists all three.
Exit: tests green; `pytest -q`, `ruff check .`, `ruff format --check .` clean.

**Step 2. Real data.** On the restored snapshot, for every stored run (root and what-if; a simulation reads its run's set): the note's firing under the old date query and the new set, computed side by side by a throwaway script that holds both queries (`/tmp`, not committed; it repeats `run_ranges`'s firing rule without building bands). And for every company on the 1st of every month from jan.2019 to dec.2026, the track record's note old against new. Report how many gain and how many lose it, separately (product lead). Exit: the counts in Results.

## Alternatives considered

- **Keep the date rule and document it.** The note would keep claiming a difference (or no difference) about forecasts the range never used; the issue is exactly that.
- **Read the origins behind each horizon and pool separately.** The note is one line for the whole range; the union over horizons and pools is the set the range draws from, as `choices_differ` reads.
- **For the track record, only each row's first origin.** The rows' counts (`n_origins`, `share_by_origin`) use every origin that repeated the forecast, so they belong in the version list.

## Files to change

`domains/evaluation/run_ranges.py`, `domains/evaluation/track_record.py`, `tests/evaluation/test_run_ranges.py`, `tests/evaluation/test_track_record.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`.

## Product impact

Serves Q5 (how sure is this forecast) in `docs/product/brief.md`. No code, field or text is added, renamed or removed: `code_differs` keeps its params and words in both `RunRanges.notes` and `TrackRecord.notes`; it can now appear on a run where it was hidden, or disappear where only unused forecasts caused it. Step 2 says how many stored runs change.

## Design review

dec.13.2026: explainer, analyst, and the product lead on *Product impact*. Analyst GO, no blockers; product lead accept, no app change.

- Analyst: the set is right for the range (the scaled pool reads `R.known(..., "pooled")` inside `known`), for non-ok origins (`load_pairs` joins ok only), one-item misses, simulations and what-ifs. Suggestions taken: tests for a half-filed miss, another company's origin in the pool and the simulation path; Step 2 covers what-if runs too. Suggestion 1 (the set is an upper bound across horizons and thin pools) is said in Step 1 rather than changed, so the two notes keep one set. Suggestion 2 (the track record's note is per company while its pooled ranges use every company): filed as #852.
- Product lead: the first screen shows no `code_differs` sentence (`webapp/answer.py` reads only quarters, dates and coverage), and the brief has no Spanish for it yet. Asked for gains and losses as two numbers in Step 2: done.
- Explainer gaps answered in Step 1: `run_id` (only `choices_note` needs it), cross-company vs per-company, the both-items rule, what "a miss" means in the tests, warm-up origins, the old query replaced, how Step 2's old rule is kept, and "every stored run".

## PR review

dec.13.2026: gatekeeper GO on PR #853 (715 evaluation tests passed, ruff clean; the two edited fixtures judged a fix, not a weakening, since their assertions are unchanged; the four new tests fail on `main`; the Exxon gain confirmed on the database). CI green.

## Results

dec.13.2026, snapshot of dec.10.2026 (2,764 stored runs, all roots; no what-if runs are stored). `run_ranges`'s note: 1 run gains it, 0 lose it; 2,007 fire under both rules (19 of them with a shorter version list), 756 stay silent under both. The run that gains it is Exxon's of 2025-05-01, made with the code of nov.25.2026: the April 2025 monthly forecast was rebuilt with that code, but none of its misses was filed by May 1, so every miss in the range comes from the older code, which the note now says. The track record's note (8 companies, 96 month-starts each, jan.2019 to dec.2026, 768 in all): 0 gain it, 1 loses it (Exxon on 2025-05-01, the same rebuilt April forecast, which is not a row yet); 4 more keep silent with a shorter list. Tests: 4,127 passed, 10 skipped; `ruff check .` and `ruff format --check .` clean. Four of the new tests fail on the old code; the other-company test passes on both (it pins that the new set keeps the pool's companies).
