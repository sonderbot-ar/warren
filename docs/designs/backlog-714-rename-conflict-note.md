# Backlog #714 item 1: a note when a rename is dropped

Issue: https://github.com/sonderbot-ar/warren/issues/714 (design review of PR #713, backlog #711, `docs/designs/backlog-711-rename-conflicts.md`) · Branch `backlog-714-rename-conflict-note` · Version v0.10.88 when merged.

Status: Done (dec.03.2026). Merged as v0.10.88 (PR #716, merge `08dd06c`); gatekeeper GO; CI green. Items 2 and 3 of #714 stay open.

## Problem

Since v0.10.87 (`_renames` in `domains/fundamentals/revenue_parts.py`), relabels of revenue parts that contradict each other on one filing day are not applied: one name relabelled two ways, a chain (X → Y beside Y → Z) or a swap (A → B beside B → A). Both names are then compared as filed, so the year earlier's name shows as removed and the new one as added, with `members_change` and no reason. A student sees a segment vanish and another appear with the same size, and nothing says the filing itself was contradictory, so it may be the same line of business under another name.

Items 2 (order a same-day 10-K/A after its original by form) and 3 (store the SEC's acceptance time) of #714 stay open in the issue: each changes which rename wins, not what the student is told, and neither case occurs on the eight companies.

## Plan

**Step 0. This doc.**

**Step 1. The dropped relabels, and a change note for them** (`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

- Words. A *part* is one fiscal period's filings on one axis (`_history`); a *day* is a filing date, across every part the caller passes: for a change, every period of the company on that axis (`_Context`); for a derived fourth quarter, its four parts (`_derive_q4`). Every row read is filed on or before `as_of` (`_rows`), so neither a relabel nor a conflict comes from a later filing.
- `_relabels(histories)`: the relabels found per filing day, as `_renames` finds them today (same definition: in one part, a member dropped and one added with the same value within rounding, the only such pair on each side, the dropped one and the added one, never a zero, never inside a recast). `_day_relabels(day)` splits one day's relabels into those applied and those dropped; `_renames` folds the applied ones as before, with the one rule change below.
- One rule change in what is dropped, found while writing the property: #711 judged each relabel only against the day's relabels left after the two-ways drop, so A → B and A → C beside B → A, all on one day, applied B → A although A was contested that day (checked on `main`: `_renames` gives `{B: A}`). Each relabel is now judged against all the day's relabels, the two-ways ones included, so that day gives no rename. This is the #711 rule's stated intent (a name both renamed and a rename target), and none of the eight companies has such a day (#711 Results).
- `_rename_conflicts(histories)`: for each day, the relabels `_renames` drops that day (one name relabelled two ways, and every relabel touching a name that is both renamed and a rename target), grouped into the sets of names they connect (a swap A ↔ B is one group, a chain X → Y → Z one group, an unrelated swap on the same day another). Returns `[(day, names)]`, oldest day first, names sorted.
- In `add_changes`, after `members_change` (`_conflict_notes`): for each group, the `removed` names (filed a year earlier, not matched) and the `added` names (filed now, not matched) that are in the group, as filed or under their newest name (analyst 2: a consistent rename W → X before an X ↔ Y swap leaves W filed a year earlier). When a group touches at least one removed and one added name, the axis change gets `rename_conflict` with params `{members` (those filed names, sorted; two or more)`, filed_at` (ISO)}. One note per set of names, dated by the newest day that holds it (analyst 1: each later filing repeats last year's comparatives, so one contradiction can recur on several days). The note never changes a figure, a match, `added` or `removed`: it only says why a possible rename was not applied.
- The rule does not look at when the conflict was filed against the two periods compared: a relabel is evidence about two names whenever it was filed, and a later day that renames them consistently already matches them (then neither is added or removed, and no note appears).
- `CHANGE_NOTE_CODES` gains `rename_conflict`, with its params documented beside the others.
- Tests: a swap repeated on two days gives one note dated by the later day; a conflict is found under a name renamed before it; two unrelated swaps on one day are two groups; a swap inside one filing gives the note with both names and the day, beside an unrelated relabel the same day that still applies (no note for it); a chain gives one note with the names of the chain that are added or removed; one name relabelled two ways gives the note; two filings on one day that disagree give it; a later day that settles the rename gives no note; a dropped relabel whose names are not both sides of the comparison (only removed, nothing added) gives no note; the contested-name example above gives no rename and one group; `_rename_conflicts` against a Hypothesis property (the #711 generator): the groups of a day are disjoint, every name a day relabels is in an applied relabel or a group, no name an applied relabel renames is in a group (its new name may be: two old names relabelled to one are kept), and the result does not depend on the part order or the spelling of names (the #711 metamorphic relation); the applied relabels equal the rule written out in the test apart from the code, every dropped pair sits inside one group, and every group is joined by dropped pairs (professor 1, 2).

Exit: tests green; `ruff check .`, `ruff format --check .`.

**Step 2. Results on the eight companies.** On the restored snapshot, `main` against this branch, as of 2026-11-30: `revenue-parts show --years 10 --json` for every company, compared. Expected: no `rename_conflict` and byte for byte the same output (no day holds a contradictory relabel; #711 Results).

## Alternatives considered

- **A note on every period whose axis touches a conflict name, without needing both sides.** Then a segment simply discontinued after a contradictory filing would carry "puede ser la misma línea de negocio con otro nombre" with nothing on the other side to be it. Requiring a removed and an added name keeps the sentence true.
- **Note the conflict on the member changes too.** Removed members have no member change, and added ones have `change: null`; the axis note with the names is where `members_change` already sits.
- **Only conflicts filed between the two periods' filings.** A rename evidenced before both periods still tells the student the names may be one line; a time window would hide it when the year earlier was read from an older filing.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `_relabels`, `_day_relabels`, `_renames` (reads both), `_rename_conflicts`, `_Context`, `add_changes`, `CHANGE_NOTE_CODES`.
- `tests/fundamentals/test_revenue_parts.py`: examples and one property.
- `docs/team-sync.md`, `docs/versions.md` on merge.

## Product impact

The revenue-parts views (`revenue_parts`, `revenue_parts_series`, the revenue-parts box planned for the first screen) and the part-change card of #698. **Adds** one axis change note code, `rename_conflict` `{members, filed_at}`, to `CHANGE_NOTE_CODES`; nothing renamed or removed. The note changes no figure, match, `added` or `removed`; the rule change drops one more kind of same-day relabel (a relabel to a name relabelled two ways that day), which then shows as removed and added with this note. `members` can hold more than two names (a chain, or one name relabelled two ways), the contradiction can come from two filings on one day, and the day can come before both periods, so the #711 sentence is revised by the front-end lead (design review): "Lo presentado el {filed_at} usa los nombres {members} de forma contradictoria, así que Warren compara cada parte con el nombre con que se presentó; puede ser la misma línea de negocio con otro nombre." The app tells the old names from the new ones by `removed` and `added`. It appears on none of the eight companies today (Step 2), so the app can add the sentence to its catalogue without a screen change. No stored number or valuation changes, and on the eight companies no match or change either (Step 2); on a day like the rule change's, a match would be dropped and its part shown as removed and added with this note.

## Results

All eight companies as of 2026-11-30, on the snapshot of dec.01.2026 (restored this run), `main` against this branch: `python -m domains.fundamentals revenue-parts show --ticker T --as-of 2026-11-30 --years 10 --json` (381 periods, 275 `member_renamed` notes).

- **The output is byte for byte the same on all eight companies.** No `rename_conflict` note; no rename, member or number changes.
- The analyst's probe of every axis and day on the restored database found no dropped relabel at all: the real reshuffles (Caterpillar 2026, P&G 2021 and 2024, Coca-Cola's Pacific, J&J's medical devices flip-flop on different days) all still apply.

## Review notes

(Design review, dec.03.2026. Each reviewer saw only this doc and the code.)

- **Explainer**, 6 gaps called blockers, all doc wording, all fixed: Step 1 said `_renames` keeps its result while the next bullet changed it (now says "with the one rule change below"); *part* and *day* defined, with the two callers (a change, a derived Q4); `as_of` stated; the uniqueness on each side stated. Taken from the ideas: "for each group"; Product impact's "no stored number changes" scoped to the eight companies. Not taken: where the app keeps its sentence (the front-end team's catalogue, not the engine's).
- **Analyst**, READY, no blockers. Taken: one note per set of names with the newest day (idea 1, test `test_one_contradiction_repeated_on_two_days_is_one_note`); names matched under their newest names too (idea 2, test `test_a_conflict_is_found_under_a_name_renamed_before_it`). Idea 3 (a conflict filed years after both periods) is the third alternative; the revised sentence states the date.
- **Professor**, GO, no blockers. Taken: two unrelated swaps give two groups; the property now checks the applied relabels against the rule written out in the test, and that groups are exactly the connected dropped pairs. Suggestion 3 (the rule change in its own commit) not taken: the step's commit names it in its body, and the PR and desk entry name it.
- **Front-end lead**, CHANGES, taken: the sentence is revised for more than two names, two filings on one day, and a date before both periods (Product impact).
