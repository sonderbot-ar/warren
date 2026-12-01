# Backlog #472: revenue by product, segment and region from the filings' notes

Issue: https://github.com/sonderbot-ar/warren/issues/472 (front-end ask, from `docs/designs/f2-input-charts.md`; route scouted in #536) · Branch `backlog-472-segment-revenue` · Version v0.10.76 when merged.

Status: In progress (dec.01.2026). Design written; Step 0 done.

## Problem

The answer to brief Q5 ("what moved revenue?") shows a "Próximamente" box where revenue by product and region should be (`docs/designs/f2-input-charts.md`, card B). Warren reads facts from EDGAR's company facts, which drop every fact that sits on an XBRL axis (`domains/fundamentals/edgar_client.py`, `COMPANY_FACTS_URL`), so no segment, product or region figure is stored.

The SEC publishes the same filings, dimensions included, as the *Financial Statement and Notes* data sets (FSN): one zip a quarter from 2009 to 2025 Q3, one a month since October 2025, listed on https://www.sec.gov/data-research/sec-markets-data/financial-statement-notes-data-sets. Each zip holds `sub.tsv` (one row per filing: `adsh`, `cik`, `form`, `period`, `fy`, `fp`, `filed`), `num.tsv` (one row per numeric fact: `adsh`, `tag`, `version`, `ddate` the period end, `qtrs` the number of quarters, `uom`, `dimh` the dimension hash, `value`, `dimn` the number of dimensions) and `dim.tsv` (`dimhash` to the members, e.g. `ProductOrService=IPhone;`). Scout #536 approved it on paper (free, no key, sec.gov public information, the filing's own `filed` date for point in time); its open question was whether segment-note facts are really in it.

## Step 0. Are they there? (done, dec.01.2026)

Checked by hand on three zips (scratch, not committed):

- **Apple FY2019 10-K** (0000320193-19-000119, in `2019q4_notes.zip`, filed 2019-10-31), tag `RevenueFromContractWithCustomerExcludingAssessedTax`, `ddate` 2019-09-30, `qtrs` 4. No dimension: 260,174M. `ProductOrService`: IPhone 142,381, Mac 25,740, IPad 21,280, WearablesHomeandAccessories 24,482, Service 46,291 (sum 260,174), and Product 213,883 (the four product lines added up). `BusinessSegments`: Americas 116,914, Europe 60,288, GreaterChina 43,678, Japan 21,506, RestOfAsiaPacific 17,788 (sum 260,174). `Geographical`: US 102,266, OtherCountries 114,230 (not a full split: 43,678 for CN is also there).
- **Microsoft Q1 FY2027 10-Q** (0001193125-26-436133, in `2026_10_notes.zip`, filed 2026-10-28), `qtrs` 1, both quarters it shows (2025-09-30 and 2026-09-30): products and services, the new segments (`AgentsAndInfra`, `DevicesAndConsumer`), the US and other countries, Azure and the other product lines. The member names carry no namespace prefix.
- Sizes: a quarterly zip is 290–345 MB in 2019–2025 (15 MB in 2009), a monthly one about 90 MB; a download took 18–31 s here. Unpacked, `num.tsv` alone is 240 MB to about 1 GB.

So the route works, and the issues are the ones the scout named: size, and a split that is not always a partition.

## Plan

**Step 1. The adapter: download and filter** (`domains/fundamentals/fsn_client.py`, new).

- `list_files(client)`: the zip names from the listing page above (the page is the source of truth; three 2010 names carry `_0`/`_1` suffixes).
- `fetch_file(name, ciks)`: download through the same User-Agent and throttle as `EdgarClient` (a new `_get_bytes`, streamed to a temp file), store the zip's SHA-256 and size, then keep only: `sub` rows of the given CIKs with forms 10-K, 10-Q, 10-K/A, 10-Q/A (and their 10-KT/10-QT kin as `ingest.FORMS` allows); `num` rows of those filings whose tag is a revenue tag in `concept_map.csv` (`canonical_name` `revenue`), `version` a us-gaap release (not the filing's own), `uom` USD, `qtrs` 1 or 4, and `dimn` 0 or 1; and the `dim` rows of the hashes kept. The filtered rows go to `data/raw/edgar/fsn/<name>.tsv.gz` with a sidecar (url, fetched_at, sha256, size, row counts); the zip is deleted. A filtered file already cached is not downloaded again unless `--refresh`.
- The CIKs are the universe's, plus a successor's where `successor_linked` (XOM's holding company).
- Tests: a small fake zip built in the test (three filings, one out of the universe, one 8-K; dimensioned and plain rows; a 2-dimension row; a company-extension tag; a non-USD row; `qtrs` 2) gives exactly the expected kept rows; the listing parser on a saved page fragment; the cache is reused; the sidecar's hash is the zip's. Exit: tests and ruff green.

**Step 2. Store** (`shared_kernel/migrations/0024_revenue_parts.sql`, `domains/fundamentals/revenue_parts.py`, new).

- Table `revenue_part_facts`: `cik`, `accession_no`, `form`, `filed_at`, `xbrl_concept`, `period_end`, `quarters` (1 or 4), `axis` (NULL for the plain total), `member` (NULL for the total), `value`, `unit`, `decimals` (FSN `dcml`), `source_file`. Unique on (cik, accession_no, xbrl_concept, period_end, quarters, axis, member). `CHECK (period_end <= filed_at)`. Table `revenue_part_files`: `name`, `url`, `sha256`, `size`, `fetched_at`, `rows`.
- `ingest_revenue_parts(conn, names)` loads the filtered files; a re-ingest of a file replaces its rows (idempotent). CLI: `python -m domains.fundamentals revenue-parts ingest [--since 2018q1] [--refresh]`.
- Tests: migration from the current schema; idempotent reload; the `period_end <= filed_at` check; rows of a file replaced on reload. Exit: tests and ruff green.

**Step 3. Read** (`domains/fundamentals/revenue_parts.py`).

`revenue_parts(conn, ticker, fiscal_year, fiscal_period, as_of)` returns, for one fiscal quarter (Q1–Q4) or year (FY):

1. **Point in time.** Only rows with `filed_at <= as_of`. For the period, the newest filing that reports any member for it wins, and every member comes from that one filing, so the parts are from one presentation (a later recast, like Microsoft's new segments in FY2027, replaces the old split as a whole, never member by member).
2. **Fiscal label.** A row's period (`period_end`, `quarters`) gets its label from the company's own revenue facts in `financial_facts` with the same end and length (Q1–Q4 or FY), so a segment period is labelled exactly as the total Warren already reads. A period with no such fact has no label and is left out.
3. **Q4.** A 10-K gives the year only. Q4 for a member is the year less Q1–Q3, each from its own newest filing as of `as_of`, only when the member appears in all four and is marked `derived`; a member missing from any of them has no Q4.
4. **Per axis, the split.** Members on one axis may overlap (Apple's Product is iPhone + Mac + iPad + Wearables; Microsoft lists Azure beside Product and Services). Code looks for the largest set of members whose sum is the filing's own total within rounding (half the rounding unit per member, from the fact's own `dcml`, the decimals the filing states: −6 is millions); ties go to the set whose members come first in name order. Those members are `in_split: true`; a member outside the split equal, within rounding, to the sum of some members inside it (Apple's Product) is `in_split: false` with `subtotal_of: [...]` naming them (searched the same way); the others are `in_split: false` ("shown in the notes, not part of a split that adds up"). An axis with no such set says `adds_up: false` and the gap to the total. At most 20 members are searched (2^20 sums); more is refused with a coded note. Q4 and the sums are plain additions of filed figures, done in the fundamentals layer as its own Q4 is (`facts._derive`); no model or valuation number is computed here.
5. **Output** (`to_dict`): `ticker`, `cik`, `fiscal_year`, `fiscal_period`, `as_of`, `currency` (`USD`), `total` (value and filing), and `axes[]` with `axis`, `adds_up`, `gap`, `members[]` (`member`, `value`, `derived`, `in_split`, `subtotal_of`, `filing` with form, accession, filed date and EDGAR link). Axis and member ids are as filed (`ProductOrService`, `IPhone`); the app owns the words students see.
6. **Series.** `revenue_parts_series(conn, ticker, as_of, years=5)`: the same for each fiscal quarter and year of the last N fiscal years, for the input charts. CLI: `python -m domains.fundamentals revenue-parts show --ticker T [--period FY2025|FY2025Q3] [--as-of D] [--years N] [--json]`.

Tests: newest filing as of `as_of` wins and a later recast is not seen before its filing date; a recast replaces the split whole; labels come from `financial_facts`; Q4 derivation and the missing-member case; the split search on Apple's members (finest split chosen, Product as a subtotal), on Microsoft-like overlapping lines, on a set that does not add up (gap reported), on rounding at the edge, and the 20-member refusal; a Hypothesis test that any chosen split sums to the total within the stated tolerance. Exit: tests and ruff green.

**Step 4. The real data.** Restore the snapshot, fetch 2018 Q1 to the latest file for the eight companies, ingest, and show for each company the last five fiscal years: which axes it reports, whether each adds up, and Apple's FY2019 figures against Step 0. Save a new snapshot. Exit: Apple FY2019 matches Step 0 to the dollar; the results table in this doc.

## Alternatives considered

- **Each filing's own XBRL instance** (EDGAR Archives, about 220 filings for eight companies over seven years, a few MB each). Lighter to download, but Warren would have to parse contexts, units and dimensions itself (stdlib XML is enough, but inline XBRL since 2019 means the extracted `_htm.xml` or an iXBRL parser). The SEC already did that parse in FSN, with the same filing dates. Kept as the fallback if FSN stops being published.
- **An open-source wrapper** (`secfsdstools`, Apache-2.0): pins `numpy<2.0` against Warren's `numpy==2.4.6` (scout #536). Rejected.
- **Keep the whole zip, filter at read time.** 15–25 GB for the full history, too large for the snapshot. Rejected; the filtered files are small.
- **Sum all members of an axis.** Wrong for Apple (Product counted twice) and Microsoft (Azure beside Products). The split search is needed.
- **A per-company member map (like the concept map) now.** Apple renamed "Wearables, Home and Accessories" in 2020; Microsoft changed segments in FY2027. A map is how a chart would join a line across renames, but which members are "the same" is a judgement; ids as filed come first, and a map is a follow-up once the app shows which joins it needs.

## Decision 8 note

Still SEC EDGAR, the source Decision 8 names; the route changes from the XBRL APIs alone to the XBRL APIs plus the SEC's FSN bulk files for dimensional facts. This is an access path behind its own adapter, not a new source, so it is recorded as a note on Decision 8, not a change to it (no owner card).

## Product impact

Serves Q5 (what moved revenue) and Q3 (what drives the growth assumption), and Q1/Q2 when a student asks for a reported figure by product or region. Adds a new call and command (`revenue_parts`, `revenue_parts_series`) and its `to_dict`; nothing existing is renamed or removed; no run, output or reading rule changes. It fills the "Próximamente" box in card B of `f2-input-charts.md`. The app gets ids as filed and must supply the Spanish words; the split flags tell it which members can be stacked to the total and which must be drawn apart.

## Files to change

`domains/fundamentals/fsn_client.py` (new), `domains/fundamentals/revenue_parts.py` (new), `domains/fundamentals/__main__.py`, `shared_kernel/migrations/0024_revenue_parts.sql` (new), tests under `tests/fundamentals/`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`, `docs/structure-guide.md` (Decision 8 note), `docs/build-plan.md` if a status line moves.
