# Backlog #791: the basis-flags check, three follow-ups

Status: built, PR open (dec.09.2026). Branch `backlog-791-basis-flags-followups`. Follows v0.10.115 (backlog #789, `docs/designs/backlog-789-basis-flags-check.md`).

## Problem

`python -m domains.evaluation ranges basis-flags-check` (v0.10.115) checks that the change-of-basis flags behind v0.10.114's line are point in time. The PR #790 gatekeeper left three notes:

1. **A flag's own date is the quarter's; the stored date it is compared with is the item's.** `run_ranges.basis_flag_dates` dates a flag by the newest filing behind its quarter's revenue and EBIT actuals. `basis_flags_check` raises `date_mismatch` when that is not the stored `baseline_errors.actual_filed_at` of the flag's own item. A company that files its revenue before its EBIT would get a false `date_mismatch` on every revenue flag. All eight companies file both on one day today, so no check shows it.
2. **A flag with no filing behind it** (every item of its quarter without a filing) reads `date_mismatch (own None, stored …)`, which names a wrong cause.
3. **The days rule has no property test.** The rule (each December 31 and each filing day and the day before) is argued in words and tested on hand-picked cases.

## Which date is a flag's own (item 1)

`hindsight.against_actuals` reads the year-earlier comparative, the figure a flag compares, on `filed`, the newest filing among the quarter's revenue and EBIT actuals (`domains/evaluation/hindsight.py`, `filed = max(...)`). So a flag's own date is rightly the quarter's.

The first draft of this doc proposed comparing it with the quarter's stored date instead of the item's. The analyst showed (design review, blocker 1) that the stored date already is the quarter's: `domains/analysis/actuals.py` `first_reported` sets `filed = max(f.filed_at for f in [revenue, *used])` and `domains/evaluation/harness.py` stores that one date on both the revenue and the EBIT row. So `date_mismatch` cannot fire falsely for a company that files revenue first, the per-item due cut is per quarter in effect, and the comparison stays as it is.

Where the gatekeeper's case really bites is one step earlier. Take revenue filed on 1 Feb and EBIT on 10 Feb (professor's suggestion: a dated example). Both stored rows say 10 Feb. On 5 Feb, `against_actuals` sees revenue but no EBIT, so it reads the comparative on 1 Feb's filings and may raise the revenue flag, dated 1 Feb. The check would call it `look_ahead` ("read before its actual was filed"), though nothing after 5 Feb was read and the pair it belongs to is public only from 10 Feb (`ranges.known` keeps a pair from the later of its two dates). So a read flag that is not yet due is now split:

- `look_ahead` (fails, a leak): its own date that day is missing or after the day, so it used a filing not yet public;
- `partial_quarter` (listed, does not fail): its own date that day is on or before the day and before its stored date, so it was read from the part of its quarter filed by then.

Since the read on a day only ever sees filings public by then, a real leak shows as a stored or stamped date that disagrees with the filings read (`date_mismatch` on the final day, or `look_ahead` from a reader that stamps a later day); `partial_quarter` names the harmless case instead of burying it among leaks. A flag read early and gone once the rest of its quarter is filed has no stored date to compare with and stays `taken_away` (fails): it says the flag changed after a filing, which a reader of flags by date would need to know.

None of the eight companies files its revenue and EBIT on different days today, so no real check has a `partial_quarter`.

## A flag with no filing (item 2)

A new kind, `no_filing`, for a final flag whose own date is empty. A flag needs an actual, so its revenue always has a fact; the date is empty only when none of the quarter's input accessions is in the filings table (`run_ranges.basis_flag_dates` keeps `f is not None`; `hindsight._filings` returns what `Filings.get` finds), a data gap (analyst, idea 3). It is found once, on the final day, like `undated` and `date_mismatch`, and is not also a `date_mismatch`. A flag with no stored date is `undated` (checked first). It fails the check. A derived quarter with only some input accessions missing gets an earlier own date and is a real `date_mismatch` (analyst, idea 4); that case is the existing `date_mismatch` test with a different own date, so no new test.

## The days rule as a property (item 3)

A Hypothesis test of `check_days`: up to 30 random filing days over 2018–2027, a random set of years 2019–2026 and a random final day; a fake reader whose state on a day is any function of which filings are public by then (on or before the day). Properties: the days are sorted with no repeats; each lies between the day before January 1 of the first year (a filing on January 1 adds December 31 before it, analyst blocker 2) and the earlier of December 31 of the last year and the day before the final day; and every state held on a day from January 1 of the first year to that end is read on some checked day or is the final day's own state (where the read and the final flags are one set, so there is nothing to compare). Hypothesis found that last case: with no filing in the years and the final day before the first December 31, no day is checked.

What it does not cover (analyst, idea 5): it assumes flags change only on stored filing days. That holds if `against_actuals` reads the comparative on the actuals' own date, never on the day asked (`hindsight.py`), and if the filings that move a flag are the ones stored. A company that files revenue before EBIT breaks the second: its revenue day is not a stored date, so it is never checked (the `partial_quarter` test shows this). A flag's origin entering on the day after its own date (`as_of < on`) cannot make a new state, since its quarter's actual is filed after the origin's date (the run forecasts only quarters after it); this is argued, not tested.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor. Exit: review recorded below.

**Step 1. The changes, with tests** (`domains/evaluation/scaled_ranges.py`: `DIFFERENCE_KINDS` gains `no_filing` and `partial_quarter`, `INFO_KINDS`, `BasisCheck.failures`, `render_check`; `domains/evaluation/__main__.py` exits 1 on failures only; `tests/evaluation/test_scaled_ranges.py`). Tests: revenue first (one `partial_quarter`, no failure, the verdict line), a flag dated after the day stays `look_ahead`, `no_filing` instead of `date_mismatch`, the Hypothesis property. Exit: `pytest -q`, `ruff check .` and `ruff format --check .` green.

**Step 2. Real run.** On the dec.08 snapshot, `python -m domains.evaluation ranges basis-flags-check`. Exit: results written below.

## Alternatives considered

- **Compare with the quarter's stored date** (this doc's first draft). A no-op: the stored date already is the quarter's (analyst, blocker 1).
- **Date each flag by its own item's filings.** The date would not be the day the flag can be read: the comparative is read on the quarter's date, so a revenue flag dated by revenue alone could look settled before the filing that can still change it.
- **Make `partial_quarter` fail too.** It would turn a harmless early read into a failed check for any company that files revenue first, which is what the gatekeeper's note warned about.
- **Check the day before the final day as well**, so the property holds without the final-day clause. It adds a check per company that sees nothing new (no filing lies between it and the final day) and changes the 546 count.
- **Fold `no_filing` into `undated`.** They have different causes: `undated` is a missing stored date (the scoring side), `no_filing` an empty set of filings (the flag side). One kind would hide which side to look at.

## Files to change

- `domains/evaluation/scaled_ranges.py` (`DIFFERENCE_KINDS`, `INFO_KINDS`, `BasisDifference` docstring, `BasisCheck.failures`, `basis_flags_check`, `render_check`), `domains/evaluation/__main__.py` (exit code)
- `tests/evaluation/test_scaled_ranges.py`
- `docs/designs/backlog-791-basis-flags-followups.md`, `docs/designs/backlog-789-basis-flags-check.md` (one line), then `docs/versions.md`, `docs/team-sync.md` on merge

## Product impact

None: an engine-only check command. No stored row, field, code, text or number the app reads is added, renamed or removed.

## Design review

dec.09.2026, on the first draft. *Analyst*: NO-GO, two blockers, both taken: the stored date is already the quarter's (`actuals.py`, `harness.py`), so item 1's proposed comparison was a no-op (the doc now says so, and the real case, a revenue flag read before its quarter's EBIT, is the new `partial_quarter`); the first draft's span was wrong for a January 1 filing (the span now starts the day before). Ideas taken: `no_filing` described as a filings-table gap; a partially resolved derived quarter is a real `date_mismatch`; the property's premise stated as not covered. The branch had been cut from a stale `main` (v0.10.110) and was rebased onto v0.10.115 before any code. *Professor*: SOUND; suggestions taken (the dated example; the path to `no_filing`); the origin argument stays argued, not tested (said in the doc). *Explainer*: 12 gaps, mostly from the stale checkout (names not found); taken: "public by then" is on or before the day, the span is defined, "random filing days" is a count, the snapshot is named.

## Results

dec.09.2026, on the dec.08 snapshot (schema 26), build `ranges_2026-11-25_1` (final day 2026-11-24): **546 checks, no difference** (exit 0) in 2 min 20 s, the same as v0.10.115: no flag has an empty date and none is read early from part of a quarter, as expected when every company files both items on one day. Nothing in the app or any stored row changes.

## PR review

Gatekeeper GO on PR #793 (ruff clean, 262 targeted tests pass, J&J re-run: 69 checks, no difference). Taken: the `partial_quarter` condition now states `own <= day < stored date` in full, so it stays right if the reader's `as_of < on` filter ever changes. Left: a test of the command's exit code with only a `partial_quarter` (the exit reads `BasisCheck.failures`, which the tests cover).
