# Backlog #711: relabels that touch one name both ways, and filings on one day

Issue: https://github.com/sonderbot-ar/warren/issues/711 (gatekeeper notes on PR #710, backlog #700, `docs/designs/backlog-700-length-rule.md`) · Branch `backlog-711-rename-conflicts` · Version v0.10.87 when merged.

Status: Done (dec.03.2026). Merged as v0.10.87 (PR #713, merge `3ff8770`); gatekeeper GO; CI green. Follow-ups #714 (a `rename_conflict` note, a same-day 10-K/A ordered by form, the SEC's acceptance time).

## Problem

`_renames` (`domains/fundamentals/revenue_parts.py`, from v0.10.86) turns relabels into "old name → newest name" so a revenue part a company renamed is compared with the same part a year earlier. A relabel is a member dropped and one added with the same value, found per part (each fiscal period a filing shows). Relabels are folded oldest filing first.

1. **Relabels in one filing across parts depend on name order.** Inside one filing the relabels are applied in the alphabetical order of the old names. Part 1 of a filing can show X → Y while part 2 of the same filing shows Y → Z. Folded in name order that gives `{X: Z, Y: Z}`; the same shape with the letters reversed (Z → Y, Y → X) gives `{Z: Y}` and loses the other rename; a swap (A → B beside B → A) gives `{B: A}`. The answer depends on the spelling of the names, not on the filing, and the filing itself is contradictory: one table says the name is Y, the other that Y is gone.
2. **Filings on one day are ordered by accession number.** Two filings on one day (a 10-K and a 10-K/A) are ordered by accession number, which need not be the order they were accepted: the number's sequence is per filer agent, and Warren does not keep the SEC's acceptance time. A 10-K/A that reverts the 10-K's rename the same day would win or lose by its number.

Neither happens on the eight companies today (Results below). Item 3 of #711 (a lesson example) was already copied to #698 and is not built here.

## Plan

**Step 0. This doc.**

**Step 1. One day, one group; contradictory relabels dropped** (`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

- Scope: one call of `_renames`, which is one axis over the parts it is given (the parts of a derived quarter, or a series' periods). A relabel is defined as before (#696, #700): in one part, a member dropped and one added with the same value within rounding, the only such pair for both, never a zero, and never inside a recast (a change that moved a value).
- Relabels are grouped by filing day (`filed_at`), not by filing. Filings on one day are not ordered against each other; consistent relabels on one day (two filings, or two parts, that rename A to B) are one rename, as two agreeing parts already were.
- Within a day, a relabel is dropped when its old name is also a target that day, or its new name is also renamed that day (X → Y beside Y → Z; a swap). The existing rule already drops one name relabelled two ways. The rule is one pass: each of the day's relabels (those left after the existing two-ways drop) is judged against all of them, so a dropped relabel still counts when judging the others. Relabels that touch neither name are kept. Two old names relabelled to one new name on one day are kept, as they were across days: the result does not depend on order, and a view that files both shows them as filed with `rename_clash` (`test_two_old_names_renamed_to_one_are_named_in_a_note`). Across days nothing changes: a later day's relabel still extends or reverts an earlier one (#700).
- Tests: a chain inside one filing gives no rename, in both letter orders; a swap gives no rename and keeps an unrelated relabel in the same filing; a 10-K and a 10-K/A on one day that disagree give no rename whatever their accession numbers, two that agree give one, and a later day still reverts it; a Hypothesis property over up to five filings of one to four relabels each (names A to E, one fixed member Z beside them, each relabel in its own part, filings on four possible days so that two often share a day with different accession numbers): the result with the parts in reverse order equals the result in order; renaming every name by a random permutation renames the result the same way (so the spelling of names never matters, a metamorphic relation); and the map holds no chain or cycle. The property and the three examples fail on `main` (checked).

Exit: tests green.

**Step 2. Results on the eight companies.** On the restored snapshot, `main` against this branch, as of 2026-11-30: `revenue_parts_series` for the last five years, every axis's members, `member_renamed` notes and `rename_clash` notes compared. Expected: nothing changes (no day on the eight companies holds a contradictory relabel, and no company has two filings on one day; analyst, Review notes).

## Alternatives considered

- **Order a day's filings by the SEC's acceptance time.** Correct, and the SEC's quarterly files carry it (`accepted` in `sub.txt`), but Warren keeps only `adsh, cik, form, period, fy, fp, filed` (`domains/fundamentals/fsn_client.py`, `SUB_COLUMNS`) and deletes each zip after loading, so it would mean a new column, a migration and downloading every quarter's file again, for a case not seen on the eight companies. Grouping by day is order-free and needs no new data. If a later item stores the acceptance time, the day group can become a time order.
- **Keep the fold but sort the day's relabels by something stable (the part's period).** Still an arbitrary order: it would pick one side of a contradiction instead of saying there is none to trust.
- **Drop the whole day's relabels when any conflict appears.** Loses relabels that the contradiction does not touch (Caterpillar renamed three segments at once in 2026); dropping only the relabels that touch the contested name keeps them.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `_renames` (group key and the conflict rule, docstring).
- `tests/fundamentals/test_revenue_parts.py`: three examples and one property.
- `docs/team-sync.md`, `docs/versions.md`, `docs/build-plan.md` on merge.

## Product impact

The revenue-parts views (`revenue_parts`, `revenue_parts_series`, the box planned for the first screen) and the part-change idea of #698: a name renamed in a filing whose own tables contradict each other, or by two filings on one day that disagree, is no longer renamed; both names are compared as filed, so the year earlier's name shows as removed and the new one as added, with `members_change`, as before v0.10.82 for any rename, and no note yet says the filing contradicted itself (a note for it, `rename_conflict`, with the front-end lead's Spanish sentence, is a follow-up issue). No code, param or field is added, renamed or removed, and nothing changes on the eight companies today (Step 2). No stored number or valuation changes.

## Results

All eight companies as of 2026-11-30, on the restored snapshot of dec.01.2026, `main` against this branch: `python -m domains.fundamentals revenue-parts show --ticker T --as-of 2026-11-30 --years 10 --json` (381 periods, 749 axes, 275 `member_renamed` notes, no `rename_clash`).

- **The output is byte for byte the same on all eight companies.** No rename, note, member or number changes.
- Johnson & Johnson's medical devices segment flips between `MedicalDevices` and `MedicalDevicesAndDiagnostics` from 2018 to 2020 (the 10-Ks file one name and the 10-Qs the other; 10-K 0000200406-19-000009, then 10-Q 0000200406-19-000033). Those relabels fall on different days, so they fold in date order as in v0.10.86 and this change does not touch them (analyst).

## Review notes

(Design review, dec.03.2026. Each reviewer saw only this doc and the code.)

- **Explainer**, 9 guesses. Answered in the doc: the scope of one call (one axis, the parts given), the definition of a relabel, the rule is one pass and judges each relabel against the day's full set, the property's generator, the results are in this doc, what a dropped rename shows. The accession-number order elsewhere (`_filings_on_axis`, which filing's view is newest on one day) is out of scope: it picks a view, not a rename, and the follow-up issue holds it.
- **Analyst**, READY. On the restored database no day holds a chain, a swap or one name relabelled two ways, and no company has two filings on one day; the real reshuffles (Microsoft 2026, P&G and Coca-Cola 2021, Exxon 2019) are disjoint one-to-one relabels. Taken: the J&J flip-flop is stated in Results. Follow-ups filed: a 10-K/A filed the same day as its original could be ordered after it by form, which Warren stores (`Row.form`), instead of grouped; and a note for a dropped rename.
- **Professor**, NO-GO on one blocker, now fixed: the property applied the part order to both sides, so it never compared one order with the other; it now asserts the reversed order gives the same map. Taken: the property draws filings on shared days with different accession numbers; the docstring states that two old names relabelled to one new name on one day are kept, and a view that files both gets `rename_clash` (existing test). Idea for the app (a note saying the rename was not applied because the filing contradicts itself) is in the follow-up issue.
- **Front-end lead**, OK. Taken: the doc cited a revenue-parts design doc and a brief question that do not exist; it now names the engine calls. Option (b): Product impact says no note appears, and the note (`rename_conflict`, with the Spanish sentence "El reporte de ese día usa los dos nombres de forma contradictoria, así que Warren compara cada parte con el nombre con que se presentó; puede ser la misma línea de negocio con otro nombre.") is a follow-up, since no company is affected today.
