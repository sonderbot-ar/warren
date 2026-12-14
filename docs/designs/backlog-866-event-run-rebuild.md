# Backlog #866: stored news event runs that no longer rebuild

Status: merged (dec.14.2026) as v0.10.142, PR #869 (merge `58742f6`). Branch `backlog-866-event-run-rebuild`. From the #859 check (PR #864), which skipped 26 of 203 stored event runs because their input had changed.

## Problem

An event run (M5, `domains/news/cluster.py`) stores a hash of the sightings it read: every article matched to the company, as its earliest sighting GDELT saw before the as-of date. `rebuild` reads those sightings again and checks the hash, then the events. It is the news analogue of reproducing a run to the cent (CLAUDE.md, invariants).

On the dec.10 snapshot (`warren-20261210T104556Z`), 26 of 203 stored runs fail that check: `items_as_of` today returns a different set than the run read.

**Cause, found on the snapshot.** All 26 runs were built on oct.31–nov.01.2026 for case-library dates. Afterwards more GDELT files were downloaded, most of them (21,108) on nov.02–03 for the M10 grid windows (`news_files.fetched_at`). Those files hold sightings GDELT saw *before* the 26 runs' as-of dates (from 2019-05-09 on), so `items_as_of` now returns more articles than the runs read: from 7 more (PG 2019-07-30) to 18,045 more (AAPL 2022-11-06). In 15 runs, 1 to 7 articles also have an earlier sighting in a later file, so their earliest sighting moved. Reading only the files downloaded by each run's `created_at` gives back the stored hash for **all 26** (numbers in *Results*).

**Was any rule broken?** No. Every sighting the runs read was seen by GDELT before the as-of date, and so is every sighting added since: nothing after `as_of` was used. The runs read less history than exists today, not later news. What broke is only the proof: `rebuild` could no longer show what a run read.

**What rests on them.** All 26 are case-library runs (AAPL 2019-05-19 … XOM 2023-10-11). Those 26 runs alone carry 2,311 stored AI classifications (M6), 151 proposal sets and 51 case statuses (counts for the 26 failing runs only; a 27th run built before the last download rebuilds already), so they are behind the M8 backtest and the M10 results for those cases. Those stored results stay valid: they were built from news public before each date, and with this fix they can be shown to rebuild again.

## Decision

The issue offers two ways: bound `items_as_of` by download time, or mark the runs superseded. Bound by download time, in `rebuild` only.

The idea has a name in the literature: a run reads a *vintage* of the news, the data as the system held it on a date, the way real-time macro data sets keep each vintage of a GDP series (Croushore and Stark 2001, "A real-time data set for macroeconomists", *J. Econometrics* 105). Two clocks: *event time*, when GDELT saw a story (`seen_at`, which decides what was public by the as-of date, the point-in-time rule), and *knowledge time*, when Warren downloaded the file (`fetched_at`, which decides what this run held). Look-ahead bias is about the first clock only; this item uses the second for the proof.

- A run's `created_at` becomes the moment it read its sightings: `run_events` takes the time before reading and stores it (until now SQLite stamped the insert, a few seconds later). For the 203 stored runs, `created_at` is the insert time, after the read; it works for them because no download ran while a run was being built (checked by the analyst on the snapshot: no file's `fetched_at` falls in a run's second, the closest is 2 seconds before; and all 203 rebuild, *Results*).
- `rebuild` reads only sightings from files with `news_files.fetched_at <= created_at`. Both are stored as `%Y-%m-%dT%H:%M:%SZ` text (`store.iso`, `store.py:31`; SQLite's default) and compared as text.
- When the same input gives a run already stored, `run_events` returns it and stamps nothing: `created_at` stays the first read.
- Limits, both loud: (1) a file downloaded again (`rematch` deletes and rewrites its sightings and upserts `fetched_at`, `store.py:62` and `:130`) is newer than the run, so the vintage can no longer be shown and `rebuild` says "input changed"; unlike ALFRED, the vintage is not append-only. (2) Ingests and event runs must not run at the same time: `fetched_at` is stamped before a file's sightings are committed (`store.py:141-147`), so a run reading in between would miss a file its rebuild counts. Today they never overlap (the closest gap on the snapshot is 2 seconds, analyst); the module docstring says so. Stamping `fetched_at` at commit would close it and is left as a follow-up.
- `run_events` itself does not change what it reads: a new run reads everything downloaded so far. So a new run for one of the 26 dates reads the extra history and is a new run with a new id, as any run on more data is.

This is not a new or changed design decision (Structure Guide Decision 2, state management and point-in-time, and Decision 8, data sources, stand); it makes the existing reproduce check hold again.

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the product lead on *Product impact*. Exit: review recorded below.

**Step 1. Rebuild reads what the run read** (`domains/news/cluster.py`). `items_as_of` gains `read_by` (an ISO UTC time, as stored): with it, only sightings whose file was downloaded by then. `run_events` stores `created_at` as the time before the read. `rebuild` passes the run's `created_at`; its "input changed" message says "from files downloaded by the run".

Tests (`tests/news/test_cluster.py`): a file stamped in the run's own second counts as read (pins `<=`); a run is stamped between the times before and after the call; a file downloaded after a run with an older sighting of a new article, and one with an earlier sighting of an article the run read: the stored run still rebuilds, `items_as_of` without `read_by` sees both, with `read_by` sees only what the run read, and a new run reads both and is a new run that rebuilds too; a file downloaded again after the run (`rematch` deletes and re-inserts its sightings and moves `fetched_at`) makes `rebuild` say "input changed", because what the run read can no longer be shown. The existing test that a sighting added before the run's time is "input changed" stays as it is.

Exit: the tests pass, and the 26 runs rebuild on the snapshot.

**Step 2. Check every stored run at once.** `python -m domains.news rebuild-events --all` rebuilds every stored run and prints each difference, each as `TICKER AS_OF RUNID12  message`, then "N of M event runs rebuilt: same events; K differ"; exit 1 if any differ, 2 if given both a run id and `--all` or neither.

Tests (`tests/news/test_report.py`, the end-to-end CLI test): `--all` on the fixture run exits 0; neither or both arguments exit 2; after the file's download time is moved past the run, `--all` exits 1 and prints "0 of 1 … 1 differ".

Exit: `rebuild-events --all` on the dec.10 snapshot reports 203 of 203.

## Results

dec.14.2026, snapshot `warren-20261210T104556Z` (schema 27).

*Before the fix* (a one-off script, the same query as `items_as_of` with and without the download bound): 177 of 203 runs match their stored hash; the 26 others match it exactly once sightings from files downloaded after the run are left out. Per run, articles read today vs by the run: CAT 2019-10-23 537 vs 525; CAT 2020-08-19 814/647; KO 2019-07-23 54/38; KO 2021-11-01 1,980/921; KO 2022-08-20 2,734/1,352; XOM 2019-08-19 782/697; XOM 2020-03-09 2,263/2,026; XOM 2020-11-30 2,718/2,360; XOM 2023-10-11 6,083/4,890; PG 2019-07-30 142/135; PG 2024-02-19 1,386/820; WMT 2022-07-25 21,841/12,582; WMT 2022-11-15 24,504/14,955; WMT 2025-08-21 36,382/19,897; WMT 2025-09-19 37,061/19,048; JNJ 2019-08-26 974/943; JNJ 2021-04-13 12,732/11,565; JNJ 2021-11-12 14,702/12,895; JNJ 2022-05-23 14,974/12,947; AAPL 2019-05-19 561/524; AAPL 2020-02-17 9,607/5,844; AAPL 2022-11-06 47,151/29,111; MSFT 2022-06-02 21,948/13,837; MSFT 2023-01-18 26,998/18,552; MSFT 2023-05-20 30,400/20,118; MSFT 2023-10-13 33,191/22,244. The newest added sighting in each run is before its case window (the 7 days ending on the date), so the added news is older history, not the week the AI reads.

*After the fix:* `python -m domains.news rebuild-events --all` (code at `c9e20c1`): "203 of 203 event runs rebuilt: same events; 0 differ", exit 0, 43 minutes. Gatekeeper's condition met.

## Alternatives considered

1. **Mark the 26 runs superseded and build new ones.** Rejected: the stored AI classifications and proposals rest on the old runs, so new runs would need new AI calls (money, Decision 10's cost rule) to keep M8 and M10 whole, and the old runs are not wrong.
2. **Bound every read, including new runs, by a case's own download time.** Rejected: a new run should read all the public news there is; the bound is only for proving what a stored run read.
3. **Store the hashes of the files read, not a download time.** Exact, but needs a migration and a new table for no gain over `fetched_at`, which is already stored per file and moves when a file is downloaded again (the case where the proof should fail).
4. **A new `event_runs.read_at` column.** Clearer name, but a migration for a value `created_at` already holds once it is stamped before the read.

## Files to change

- `domains/news/cluster.py`: `items_as_of(read_by=)`, `run_events` stamps `created_at`, `rebuild` reads with the bound.
- `domains/news/__main__.py`: `rebuild-events --all`.
- `tests/news/test_cluster.py`, `tests/news/test_report.py`.
- `docs/versions.md`, `docs/team-sync.md` after the merge.

## Product impact

None. No call, output, field, code or English text the app reads is added, renamed or removed; the brief's questions Q1–Q15 (`docs/product/brief.md`) are unaffected. Event runs are internal to M5–M6. A run on a date after this change reads the same news as before.

## Follow-ups (not in this item)

- `domains/llm/cluster_check.py` (#859) skips runs whose input changed; it could read with the bound and use all 203. A new draw would be a new result, so it waits for #865's retune.
- Stamp `news_files.fetched_at` when a file's sightings are committed, not before, so an ingest beside a run can't break the proof (analyst).
- A new pipeline run for one of the 26 dates builds a new event run (more history), so its AI step makes new calls. Expected behaviour for more data; noted for whoever re-runs those cases.

## Review

dec.14.2026, design stage.

- **Explainer** (7 points to guess): how the no-overlap claim was checked, same-second reads, the time format, rematch's effect, a reused run's stamp, which decisions, the output line format. All answered in *Decision* and *Plan* above.
- **Analyst: accept with changes.** The stored hash still decides, so a wrong bound can only fail loudly; point-in-time unchanged (`cluster.py:105`); formats match; no download within a second of any stored run (closest 2 s); all writers of `event_runs` go through `run_events` (`nodes.py:286`, `extract.py:265,339`). Asked for: the real result before merge (done, *Results*), the concurrency limit written down (done, doc and docstring), a same-second test (added), counts scoped to the 26 (done). Stamping `fetched_at` at commit: follow-up, not this item.
- **Professor: accept with changes.** Defensible as vintage data (Croushore and Stark 2001) and bitemporal design (Snodgrass 1999); reading less older history is not look-ahead (Bailey et al. 2014). Asked to name the concept and say the vintage is not append-only: done in *Decision*. Lesson idea, "two clocks", taken for the desk.
- **Product lead: agree, none.** Nothing the app calls is in the diff; only developer CLI text changes.
