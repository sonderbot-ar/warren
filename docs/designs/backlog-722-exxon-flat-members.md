# Backlog #722 item 4: Exxon's quarterly segments filed as flat region members

Issue: https://github.com/sonderbot-ar/warren/issues/722 (item 4, from the analyst on PR #721; and the two non-blocking tests from the gatekeeper on PR #724) · Branch `backlog-722-exxon-flat-members` · Version v0.10.92 when merged.

Status: Done (dec.04.2026). Merged as v0.10.92 (PR #726, merge `d1edd83`); gatekeeper GO; CI green. Follow-ups #727.

## Problem

Exxon's 10-Qs from 2018 to 2022 file each segment's revenue as two one-axis custom members on the segment axis, named for the segment and a region: `BusinessSegments=UpstreamUnitedStates` and `BusinessSegments=UpstreamNonUs` (also spelled `ChemicalNonUS`, `DownstreamNonUS` in 2018–2019). Warren reads one-axis members as filed, so as of 2026-10-30 these quarters show seven or nine "segments" (Downstream US, Downstream outside the US, Chemical US, ...), while the years (read from the 10-K's `Segment × US/NonUs` pairs since v0.10.90) show three or four segments. A student comparing Exxon's quarters with its years, or asking which business moved revenue in a quarter (brief Q5, Q10, the revenue-parts box beside card B), gets the regions mixed into the business list.

Affected: 15 periods (fiscal 2018 Q1–Q3, 2019 Q1–Q3, 2020 Q1–Q3, 2021 Q1–Q3, 2022 Q1–Q3). No other company files segment members that pair this way: Walmart's `WalmartUS` and `SamsClubUS` have no `NonUs` partner.

## The rule

The same partition as v0.10.90 (srt `NonUsMember` is every country but the United States, so the two halves are the whole segment), applied to the member name instead of a second axis:

- On a segment axis only (as for the v0.10.90 pairs): J&J's region `WesternHemisphereExcludingUS` ends in "US" but means the opposite.
- `flat_half(member)`: a one-axis member whose name is a non-empty segment name followed by a NonUs ending (`NonUs`, `NonUS`, checked first because "NonUS" also ends in "US") or a US ending (`UnitedStates`, `US`) is a candidate half: `UpstreamNonUs` → (`Upstream`, `NonUs`).
- A segment is summed only when one filing, on one tag, for one period, gives exactly one NonUs half and one US half, both one-axis rows, and does not file the segment's own name on that tag. A name alone is never read: `WalmartUS` without `WalmartNonUs` stays as filed, and a segment filed whole is never summed again.
- The summed segment is read like the v0.10.90 pairs: `SUMMED_FORM`, the two values added, the coarser precision, the halves on `AxisView.summed`.

## Plan

**Step 0. This doc.**

**Step 1. Read a segment from its two flat halves** (`domains/fundamentals/revenue_parts.py`, `tests/fundamentals/test_revenue_parts.py`).

- `FLAT_HALF_ENDINGS`, `flat_half`, `_flat_halves`; `_filing_view` folds the halves into the segment after the v0.10.90 pairs; module docstring rule 1.
- Output: every `summed_from` entry **adds** `filed_as` (the filed member name for a flat half, `null` for a v0.10.90 pair half); for a flat half `axis` is the segment axis (`BusinessSegments`) as filed, and `member` is still the region (`NonUs`, `US`).
- Tests: `flat_half` edge names (`ChemicalNonUS`, `WalmartUS`, a bare `US`); the Exxon-like 10-Q reads Upstream and Chemical with their halves and adds up; Walmart-like lone names and a segment filed whole beside its halves stay as filed; halves of two periods, or a half filed twice, are not summed; a year-on-year change on flat halves compares segments in one table.

Exit: tests green; `ruff check .`, `ruff format --check .`.

**Step 2. The two gatekeeper tests from PR #724** (tests only, unrelated to flat members; carried here because they are small): an axis over the item cap or the member cap gives `null` evidence, even with an `IntersegmentElimination` item; a plural `IntersegmentEliminations` falls to the other-name codes, as an item and as a member.

**Step 3. Results on the eight companies.** On the restored snapshot (`warren-20261201T104217Z`), `main` against this branch, as of 2026-10-30, `revenue-parts show --years 9 --json` for every company. Exit: only Exxon differs, and only in the 15 periods above plus `filed_as` on the v0.10.90 halves.

## Results (dec.04.2026)

- **Seven companies:** byte for byte the same.
- **Exxon, 15 periods change**, every one still adding up to its filed total:
  - fiscal 2018 Q1 to 2021 Q1 (ten quarters): seven members become four, Downstream, Chemical, Upstream and Corporate and Financing. FY2020 Q1: Downstream 44,688M (29,304 + 15,384), Chemical 6,096M, Upstream 4,344M, corporate 6M.
  - fiscal 2021 Q2, Q3 and 2022 Q3 (read from the 2022 10-Qs, after the reorganisation): nine members become five, Energy Products, Upstream, Chemical Products, Specialty Products and corporate.
  - fiscal 2022 Q1, Q2: the members were already segments (from the 2023 10-Qs' pairs); their year-earlier sides were flat. FY2022 Q2 against FY2021 Q2 now compares segment by segment (Upstream +100%, Energy Products +79%) instead of saying `members_change`.
  - Year-on-year `member_renamed` notes on the halves' respellings (`DownstreamNonUS` → `DownstreamNonUs`) disappear in fiscal 2018 Q3, 2019 Q1 and Q2, since the halves are summed; the corporate line's rename notes stay.
- **Unchanged and still open:** Exxon's derived fourth quarters of 2019–2021 still say `q4_members_differ`, now only because its 10-Ks name the corporate line `Corporateandfinancingmember` and its 10-Qs `CorporateAndFinancing` (a spelling, not a rename Warren can see; filed as a follow-up). Q3 2023 still has no segment split.
- After review (segment axes only): the same outputs on all eight companies.
- Tests: all pass; ruff clean.

## Design review (dec.04.2026)

- **Analyst: READY.** Checked against the filings: Q1 2020 10-Q (0000034088-20-000037: Upstream 1,777 + 2,567, Downstream 15,384 + 29,304, Chemical 2,296 + 3,800, corporate 6, total 55,134) and Q3 2022 10-Q (0000034088-22-000064: Energy Products 31,324 + 50,215 = 81,539, Upstream 4,163 + 8,770 = 12,933, total 106,512); the branch matches to the million. Intersegment revenue is a separate table on another tag, so it cannot leak in. `flat_half` over every one-axis member in the store matches only Walmart's `WalmartUS`, `SamsClubUS` and J&J's `WesternHemisphereExcludingUS` outside Exxon, none with a partner. Taken: the quarter-and-year claim narrowed (Product impact); the fold limited to segment axes, with a test on J&J's name. The corporate spelling stays a follow-up.
- **Professor: SOUND.** A custom member carries only its filer's meaning (XBRL Dimensions 1.0), so the rule borrows `NonUsMember`'s meaning from the name; the one-filing, one-tag, one-period, both-halves guards make a wrong pairing very unlikely; XBRL US rule DQC 0216 asks filers to use the standard `NonUsMember` for exactly this split, so these members are a non-standard form of what v0.10.90 reads. Taken: Step 2 marked as unrelated tests. On "adding up proves nothing about the pairing": agreed, so the pairing was checked by hand against the filings' own line labels (analyst, above). Not taken now: quoting DQC 0216 (the page could not be opened).
- **Explainer** (16 guesses). Taken: segment axes only, `member` always `NonUs` or `US`. The rest are rules from v0.10.90 and the module docstring, which this doc cites rather than restates.
- **Product lead: READY.** The app does not read `summed_from` yet; the *Fuente* sentence reworded and the filed names kept out of student text (Product impact).

## Alternatives considered

- **Leave the flat members as filed** (v0.10.90's choice). Correct but unhelpful: quarters and years then list different things, and no quarter's business mix can be compared with its year.
- **A list of Exxon's member names.** Companies as data (Decision 11, guardrail 2) favours a rule; but a per-company list would break on the next spelling (`NonUS` against `NonUs` already changed in 2019). The rule asks for both halves in one filing, which a list could not check better.
- **Match names case-insensitively or with other region words** (`International`, `Domestic`). Only `US` and `NonUs` partition the world by definition; Coca-Cola's `International` and Walmart's `WalmartInternational` are not complements of anything Warren can check. Rejected.
- **Fold the corporate line's spellings here too** (`Corporateandfinancingmember` ≡ `CorporateAndFinancing`). It would unlock Exxon's 2019–2021 derived Q4s, but it is a rule about member identity across filings on every company, not about halves; filed as a follow-up.

## Files to change

- `domains/fundamentals/revenue_parts.py`: `FLAT_HALF_ENDINGS`, `flat_half`, `_flat_halves`, `_filing_view`, `_summed_from`; module docstring rule 1.
- `tests/fundamentals/test_revenue_parts.py`.
- This doc; on merge `docs/versions.md`, `docs/team-sync.md`, `docs/build-plan.md` (no milestone row; backlog item).

## Product impact

Brief Q5, Q10, and Q3 through the DCF's cells: the revenue-parts box in card B (`docs/designs/f2-input-charts.md`). Q14 (Exxon and OPEC) gains Upstream by quarter from 2018.

- **Exxon's quarters 2018–2022 list segments, not segment-region pieces.** For 2018–2020 and 2021 Q1 the box draws the same bars for a quarter as for its year. Not for 2021 Q2, Q3 (read from the recast 2022 10-Qs, new segment names, while FY2021 keeps the old) or 2022 (the year is gross of sales between segments, `members_include_intersegment` true; its quarters are outside sales); both were so before and are flagged in the output.
- **Added field:** every `summed_from` entry gets `filed_as`: `null` for a half filed as a segment × region pair (v0.10.90), or the filed member name for a half filed as one member (`UpstreamNonUs`). For a flat half `axis` is `BusinessSegments` (as filed), no longer always `Geographical`; `member` is always exactly `"NonUs"` or `"US"`, whatever the filing's spelling (`ChemicalNonUS`, `UpstreamUnitedStates`); the filed spelling is only in `filed_as`. Match halves by `member` as before, never by `axis` or position. Nothing renamed or removed.
- *Fuente* (product lead, one phrase changed so it reads for two columns or two lines): "{empresa} no reporta los ingresos de {segmento} en una sola cifra: los da en dos partes, Estados Unidos (US$ {us} millones) y el resto del mundo (US$ {non_us} millones). Warren suma las dos, que vienen del mismo reporte. [Ver reporte]". The filed names (`filed_as`) never go in the sentence (brief: no XBRL identifiers in student text); show them only in the panel's source detail, labelled "nombre en el reporte".
- No new code, note or refusal. No other company's output changes.
