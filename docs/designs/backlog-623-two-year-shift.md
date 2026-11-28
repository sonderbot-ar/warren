# Backlog #623 item 1: the misdated-figure scan also looks two years back

Issue: https://github.com/sonderbot-ar/warren/issues/623 (item 1, from the analyst's review of `backlog-613-misdated-scan.md`) · Branch `backlog-623-two-year-shift` · Version v0.10.63 when merged.

Status: In progress (nov.28.2026).

## Problem

The scan in `domains/fundamentals/misdating.py` (v0.10.57) flags an annual figure a 10-K gives year Y that is exactly the figure filed earlier for Y−1 under the same tag, when the filing gives Y−1 no equal figure and no filing on another year gives Y that figure. Its docstring and the quality report name a blind spot: "a figure moved two years". A 10-K presents three years of income statement (Regulation S-X 3-02), so a comparative column can be mis-tagged by two years as easily as by one; SEC staff's reminder of 2022-01-14 names the error as "using an incorrect year when tagging comparative prior period information" without limiting it to one year.

The analyst measured it on the snapshot of nov.27.2026: comparing Y with Y−2 gives 8 raw hits (Coca-Cola net income 2013, J&J capitalized interest 2014, Microsoft interest paid 2020) and 0 after the scan's two conditions. So the extension closes a listed blind spot at no noise today.

## Plan

**Step 0. This doc.**

**Step 1. Two-year shifts in the scan.** In `misdating_candidates`:

- For each annual fact (Y, figure v, filing F), test the shapes in order: shift 1 (Y−1), then shift 2 (Y−2). A shift k matches when an earlier filing (`filed_at` strictly before F's) gave Y−k the figure v under the same tag, F gives Y−k no figure equal to v, and no filing on another year gives Y the figure v (the existing corroboration rule, amendments of the same report still do not count).
- Shift 2 has one more condition: F gives Y−1 no figure equal to v either. If F shows v for both Y and Y−1, the figure is a run of equal years (a rounded figure repeated), not a column moved two years. (Under shift 1, that case is already skipped by "F gives Y−1 no equal figure".)
- A fact that matches shift 1 is reported once, as shift 1; shift 2 is only tried when shift 1 does not match. One candidate per (item, tag, Y, F), as today.
- `MisdatingCandidate` gains `shift` (1 or 2). `stated_fiscal_year` becomes `fiscal_year − shift`, the year to look for in F's text; `prior_accession_no` and `prior_filed_at` name the earliest earlier filing that gave that year the figure. Every caller already reads `stated_fiscal_year` (the quality report line, `misdated_facts.scan`, `proposed_row`), so their text follows with no change; the docstring's comment on `prior_accession_no` says "Y−shift".
- The quality report's section intro and the module docstring describe both shifts and drop "moved two years" from the blind spots (a figure moved three or more years, or moved and revised, stays one).
- Tests (`tests/fundamentals/test_misdating.py`): a figure filed for 2014 in the FY2014 10-K and for 2016 in the FY2016 10-K (none for 2014 or 2015 equal in the FY2016 10-K) is found with `shift` 2 and `stated_fiscal_year` 2014; not found when F also gives Y−2 the same figure, when F gives Y−1 the same figure, when another filing on another year gives Y the figure, when the Y−2 figure was filed after F; a three-year gap is not found; a fact matching both shifts is reported once as shift 1; the existing Coca-Cola shape has `shift` 1; the quality report line says "the same as FY2014" and asks about 2014; `misdated_facts.proposed_row` for a shift-2 candidate puts 2014 in `stated_fiscal_year`.
- Exit: `python -m pytest -q`, `ruff check .`, `ruff format --check .` green.

**Step 2. Real data.** On the restored snapshot: `python -m domains.analysis misdated-scan` as of the latest day still lists exactly Coca-Cola FY2016 and FY2019, both "listed", shift 1, exit 0; `misdating_candidates` on the first of every month from 2009-01 to 2026-12 finds those two and nothing else (or, if a shift-2 candidate appears, it is written here with its filings and a backlog issue to read its text); the 8 raw two-year hits are recounted. `reproduce --all` to the cent (the scan only reads).

## Alternatives considered

- **Any shift (Y−k for every k).** A 10-K shows three years, so a mis-tagged comparative can land at most two years off; a larger gap is not this error, and every extra year compared adds chances for a rounded figure to repeat by chance.
- **A forward shift (Y+1).** The analyst found 0 hits; a figure can only match one filed *earlier* for a *later* year when a filing tagged a future year, which is item 4 of the issue (a filing's own year), not this shape. Left out.
- **Report a fact under both shifts.** It is one figure in one filing; a person reads one sentence. The nearer year is the likelier mistake, so it is the one named.

## Product impact

None. The scan reads facts and prints; no run, note, output or field changes. Like v0.10.57, it serves the trust behind the cost-of-debt chart's `misdated_fact_left_out` note (brief Q5; the `cost_of_debt` cell on Q3, Q4 and Q8): a misdated figure is more likely to be found and listed. `stated_fiscal_year` on a listed row in `misdated_facts.csv` already allows any year other than the fact's own, so a two-year row needs no loader change. Nothing for the front-end team to change.

## Files to change

`domains/fundamentals/misdating.py`, `domains/fundamentals/quality.py` (section text), `tests/fundamentals/test_misdating.py`, `tests/analysis/test_misdated_scan.py` (a shift-2 proposed row), `domains/analysis/reading_rules.md` (a row under version 16 if the fingerprint moves: read only, no run reads a different figure), this doc; on merge `docs/versions.md`, `docs/team-sync.md`. `docs/structure-guide.md` and `docs/build-plan.md` unchanged (no decision changes; backlog item).
