# Backlog #859: how often the news grouping splits or merges a story wrongly

Status: merged (dec.14.2026) as v0.10.141, PR #864 (merge `8da20de`). Branch `backlog-859-cluster-check`. From the dec.13.2026 scout run (#858, HLGD, NO-GO), where the analyst found that M5's promised check of event clustering was never delivered.

## Problem

M5 groups a company's matched articles into events with a single-pass rule (`domains/news/cluster.py`: join the most similar open event seen within 48 hours if title Jaccard ≥ 0.30, or ≥ 0.15 with 3 shared non-generic themes). `docs/designs/m5-news-ingestion.md` line 65 promised: "Step 5 reports from the hand-checked sample how many events are split or merged wrongly, and separately how many joins came from the theme branch." No design, build-plan or team-sync entry reports it. The thresholds were fixed before the real run and have never been scored against labels.

This matters because M6's AI reads the events, not the articles: each case gets the 15 largest events by source count with at least 2 sources still running in the case window (`domains/llm/extract.py`, `choose_events`). A wrong merge puts an unrelated headline into an event the AI classifies; a wrong split halves a story's source count, which can push it out of the 15 or under the 2-source floor.

This item measures and records a baseline. It changes no threshold and no stored event. A threshold change after it is a new version (M5 design, line 65).

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the product lead on *Product impact*. Exit: review recorded below.

**Step 1. Theme joins recorded per article.** `cluster.Event` gains `themed: set[str]`, the article ids that joined through the theme branch (`joined_by_themes` stays, equal to `len(themed)`). Nothing stored changes: `describe`, `run_events` and `rebuild` don't read it.

Tests (`tests/news/test_cluster.py`): the existing theme-join test also checks `themed`; the full-scan equivalence test compares `themed` too; `len(e.themed) == e.joined_by_themes` on the random set.

**Step 2. The draw (`domains/llm/cluster_check.py`, command `python -m domains.llm cluster-sample --seed N`; in `llm`, not `news`, because it reads M6's choice of events and `news` sits below `llm` in the import layers, `tests/shared_kernel/test_import_layers.py`).**

*Runs.* Every stored event run whose stored `params_json` equals what `run_events` would store today (`PARAMS`, the alias set's hash and the headline rule's hash); others are skipped and counted (on the dec.10 snapshot all 203 runs share one). Each run's articles are read with `items_as_of` and clustered again with `cluster.cluster`; a run whose input hash differs from the stored one, or whose events differ from the stored ones (`rebuild`'s check), is skipped and counted. Its events are then chosen with M6's own `choose_events`, with the run's own case window (`extract.window_start(as_of)`): the at most 15 events, with 2 or more sources, the AI reads for that date. Each run is one date and one window; grid and case runs are read alike.

*Merge rows (a wrong merge).* Every article of a chosen event except its first (by `seen_at`, then `article_id`, the order `cluster` reads). The labeller sees the article's headline against the event's first five headlines (`SEED_ARTICLES`, the words the rule compares joins with; for an article that is itself one of the five, it is left out of the list). Three disjoint strata, by the article's role:
- `themed`: it joined through the theme branch (Step 1);
- `shown`: otherwise, it is one of the at most 25 headlines the AI is shown for the event (`extract.choose_headlines`);
- `rest`: otherwise. These matter only through the event's source count, which ranks events.

*Split rows (a wrong split).* A pair of chosen events of the same run whose time spans (`first_seen`–`last_seen`) come within 48 hours of each other. The labeller sees each event's first five headlines. This is the failure that costs the AI a slot: a story split into two chosen events takes two of the 15 and pushes another story out (on JNJ 2021-04-13, the vaccine pause holds four slots, analyst review). At most 105 pairs a run. Split pairs of articles (two events sharing a word) were the first plan and were dropped: one run has 12.7 million such pairs, nearly all truly different (analyst blocker 1).

*Overlap and order.* A merge row is kept once per (event's first article, article); a split row once per pair of event first articles; the earliest run by `as_of` keeps it, and later runs' groupings of the same articles are not scored again (about 3% of Apple's joins, analyst).

*Era.* `url_words` when the row's earliest article was first seen before 2019-10-01 (GDELT kept URL words, not page titles, before then), else `titles`. Rows in the URL-words era go to their own pooled stratum.

*Draw.* `random.Random(seed)` over the pool sorted by (kind, stratum, ticker, ids). Per company, from the `titles` era: 15 `shown`, 10 `rest`, 10 `themed` merge rows and 20 split rows (all when fewer). Pooled over companies, from the `url_words` era: 10 merge rows (any stratum) and 10 split rows. 460 rows on the dec.10 snapshot (8 × 55 + 20). Then, by the same generator, 40% of each (company, kind, stratum) cell (rounded half to even, as Python's `round`) is marked for the second labeller. A new draw leaves out rows already in the file. A draw is refused if its seed is already there. Rows go to `domains/llm/cluster_sample.csv` (columns `draw kind stratum era ticker as_of run_id key headlines_a headlines_b label reason second_label second_reason`; `headlines_a` is the article or event A's headlines, joined with ` || `, `key` the sorted ids). Pool sizes go to `domains/llm/cluster_pool.csv` (`draw kind stratum era ticker pool distinct_events`).

Tests (`tests/llm/test_cluster_check.py`, on an in-memory database written with the store's own functions): a merge row for each joined article and none for a one-article event; an event the AI doesn't read gives none; the three strata are disjoint and `themed` follows Step 1; a split row needs two chosen events within 48 hours, and none across runs; a row seen in two runs is kept once; era by first sighting; the same seed gives the same draw and another seed another; a second draw leaves out drawn rows; a seed already in the file is refused; a run on other parameters is skipped and counted.

**Step 3. Scoring (`python -m domains.llm cluster-report`).** Labels `same`, `different`, `unclear`, by the rubric below. Per draw, kind, stratum, era and company, and pooled:

- wrong-merge rate = `different` ÷ (`same` + `different`) on merge rows; wrong-split rate = `same` ÷ (`same` + `different`) on split rows; each with its 95% Wilson interval (`report.wilson`) and `unclear` counted beside. The split rate is the share of nearby pairs of chosen events that are one story, a lower bound on splits (two halves more than 48 hours apart, or one half outside the chosen 15, are not in the pool); the report's header says so.
- the pooled merge rate weighted by each (company, stratum)'s pool, and the pooled split rate weighted by each company's pool, beside the plain shares; the report says that Apple, Walmart, Microsoft and J&J hold about 85% of joins.
- the number of distinct events behind each cell's rows, since rows of one event are not independent (Kish 1965); intervals are read as approximate where it is well below the row count.
- the theme branch: in the full population, theme joins ÷ all joins in the chosen events, per company; in the sample, the `themed` stratum's rate.
- agreement between the labellers on `same` against the rest, pooled per kind: raw agreement, prevalence of `same`, Cohen's kappa and PABAK (Byrt, Bishop & Carlin 1993), kappa only on 10 or more shared rows. A pooled kappa below 0.6 *with* PABAK below 0.6 goes to the owner as a decision card before the rates are read; a low kappa with high PABAK is the prevalence effect (Feinstein & Cicchetti 1990) and is reported, not escalated.

No gate: the M5 design set none. Fixed before the draw, what would justify a backlog issue to retune the thresholds: a pooled wrong-merge rate on `shown` headlines whose Wilson low end is above 10%, or a pooled wrong-split rate whose low end is above 10%. Either result is reported; no threshold changes in this item. The report goes to `data/reports/llm/cluster_check.md` and its numbers into this doc. The URL-words strata (10 rows) are indicative only.

Tests: rates and intervals on a hand-made labelled file; `unclear` out of the rates and counted; an unfinished draw reported as pending, not scored; kappa only on 10 or more rows; PABAK; the pool-weighted rate.

**Step 4. Labels and results.** Seed 20261214 on the dec.10 snapshot (`warren-20261210T104556Z`). First labeller: the `data-steward` agent (Sonnet) labels every row with a one-line reason, seeing only the headlines (never the kind, stratum, run or company's other rows). Second: the `analyst` agent (Opus, a different model) labels the marked 40% without the first labels. Both get the rubric below, word for word. Labels are committed in `cluster_sample.csv`. LLMs label text only (Decision 9); code computes every rate. No person labels a subset in this item (the professor's suggestion, Pangakis et al. 2023): the owner can be asked later if the two models disagree or the rate is near the trigger.

### Rubric (written before the draw)

M6 reads an event to name its type and propose a shock, so two headlines are the **same** story when they report the same happening or one directly caused by it: the seminal event and its direct reactions (TDT's topic, Allan 2002).

- `same`: "Apple reports record Q3 revenue" and "Apple shares rise after Q3 beat"; "J&J vaccine paused over clot reports" and "Europe delays J&J rollout after U.S. pause"; two outlets' wordings of one announcement.
- `different`: two separate announcements on the same day ("Microsoft raises dividend" and "Microsoft sued over Teams bundling"); a roundup or market wrap that only lists the company among others, against a story about the company; two quarters' results; a product review against an earnings story.
- `unclear`: a headline too thin to tell (URL words with no content, a site name, an empty title).

For a split row, compare the two lists as wholes: are they mostly the same story? For a merge row: does the one headline belong with the story the five headlines tell?

## Results

dec.14.2026, snapshot `warren-20261210T104556Z` (schema 27), draw 20261214 (`python -m domains.llm cluster-sample --seed 20261214`, then `cluster-report`). 177 of 203 stored event runs used; **26 skipped because their input changed**: the sightings known by their date are no longer the ones they were built from (checked: `items_as_of` read directly gives the same hash mismatch, so `rebuild-events` would fail on them too; filed as a backlog issue). 36,449 candidate rows; 460 drawn and labelled, 184 by both labellers.

**Agreement.** The two labellers (Sonnet on all rows, Opus on the 184 marked) agreed on every shared row: kappa 1.00, PABAK 1.00, on merge rows (prevalence of `same` 0.91) and split rows (0.16). Nobody used `unclear`. Perfect agreement between two models is a reason for caution, not comfort: most rows are easy (near-identical headlines), and both models may share the same reading of the hard ones. No person has labelled a subset; that stays a later ask (Review, professor).

**Pooled, titles era:**

| Rows | n | Errors | Rate | 95% interval | Weighted by pool |
|---|---|---|---|---|---|
| merge, all | 280 | 19 | 7% | 4%–10% | 1% |
| merge, shown to the AI | 120 | 5 | 4% | 2%–9% | 1% |
| merge, the rest | 80 | 0 | 0% | 0%–5% | 0% |
| merge, joined through themes | 80 | 14 | 18% | 11%–27% | 7% |
| split (two chosen events, one story) | 160 | 26 | 16% | 11%–23% | 17% |

URL-words era (indicative, 10 rows each): merge 0 of 10, split 5 of 10. Theme-branch joins: 1,909 of 27,155 joins in the chosen events (7%); per company from 2% (Coca-Cola) to 14% (Caterpillar) and 15% (Exxon). Per company, the theme stratum's errors sit in Caterpillar (7 of 10) and Exxon (4 of 10); split errors are highest at J&J and Coca-Cola (6 of 20 each). Full table: `data/reports/llm/cluster_check.md` (rebuilt from the committed CSVs).

**What the errors are.**
- *Merges.* Every one of the 19 merge errors is a stock-holding notice ("Fund X sells 372 shares of Johnson & Johnson") joined to other funds' notices or, at Exxon, to a dividend notice and a "trading down 1.1%" item. Each notice is a separate filing, so the rubric says `different`; none is a real story joined to another real story. Outside those notices the sample found no wrong merge (0 of 261). Caterpillar's and Exxon's theme joins are almost all such notices: the theme branch is what lets one template headline join another.
- *Splits.* The real failure. One story split into two of the 15 events the AI reads: J&J's break-up (two events on 2021-11-12, twice), the talc baby-powder exit, the vaccine pause; Coca-Cola's quarterly results (three dates); Microsoft's 2025 layoffs (twice) and the JEDI injunction; Walmart's next-day delivery (three pre-2019-10 pairs), mask rule and CEO change; Exxon's Nigeria sale and the Engine No. 1 proxy fight. Different outlets' wordings of one announcement share too few title words to reach Jaccard 0.30 ("J&J splitting into two companies" against "Johnson & Johnson is breaking up Band-Aids and pharmaceuticals").

**Against the trigger fixed before the draw.** Shown-headline merges: low end 2%, under 10%, no retune for merges. Splits: low end **11%, above 10%**: the result justifies a backlog issue to retune the joining rule for splits (filed). Nothing changes in this item.

**What it means for the AI's events.** On a busy date about one in six nearby pairs of the events the AI reads is one story told twice, so a big story can take two or three of the 15 slots and its source count is split between them. The AI then reads the same news twice and sees less of the rest. Wrong merges are rare and harmless in kind: holding notices grouped with holding notices.

## Alternatives considered

- **Every within-event pair, not article against the event's first headlines.** Pairs grow with the square of event size, so one 400-article event would dominate the sample. An article against its event's first five headlines asks the question the rule answers for each join (does this belong with the story it joined?) and weighs events by their articles, as the AI sees them. Those five carry the words the rule compares joins with (`SEED_ARTICLES`), so a drifted article is judged against what it joined; for an article that is itself among the first five, the list can include seeds that arrived after it.
- **B-cubed or pairwise F1 on fully labelled events** (Bagga & Baldwin 1998; Amigó et al. 2009). Needs every article of a sample of events labelled into gold groups: far more labelling, and the gold grouping of a busy week is itself contested. Pair labels give the two rates the M5 design promised with one question per row.
- **A public labelled set (HLGD).** Rejected in #858: it scores paraphrase pairs, not Warren's union rule on GDELT titles.
- **Change the thresholds now.** Out of scope: this records the baseline the M5 design asked for first.

## Files to change

`domains/news/cluster.py` (Step 1), new `domains/llm/cluster_check.py`, `domains/llm/__main__.py` (two commands), new `domains/llm/cluster_sample.csv` and `domains/llm/cluster_pool.csv`, `tests/news/test_cluster.py`, new `tests/llm/test_cluster_check.py`, this doc, and on merge `docs/versions.md`, `docs/build-plan.md` (M5 row note), `docs/team-sync.md`, and a line in `m5-news-ingestion.md` pointing here. The `docs/team-sync.md` entry gives the two rates, so the front-end team can decide whether Q5's and Q6's news lines need a note.

## Product impact

None on any screen or call the app reads: no field, code, text or number changes. Brief questions 10–15 (*Eventos*) are answered from the case library and past cases, not from these events; the events feed the AI's shock proposals (M6) behind the pipeline. The events reach students indirectly, through M6's news shocks: Q5's shocked p10–p90 range on a run with a simulation, and Q6's track record `grid` section, whose news line compares forecasts with and without news shocks (product lead). Neither number changes here. The result tells both teams how much to trust an event's headline list and source count, which the app may show later beside a news shock; if the wrong-merge rate is high, that is a reason not to show event groupings to students as facts.

## Review

dec.14.2026, Step 0.

- **Explainer** (17 points where a builder could guess): answered in the plan: the 48 hours on time spans, the run's own window via `extract.window_start`, which events (`choose_events` per run), the first article by `seen_at` then id, fallbacks when a pool is small, a seeded 40% with Python rounding, a new draw skips drawn rows, the columns, kappa with PABAK, the weights, the seed, and what a failed rebuild does.
- **Analyst** (NO-GO, three blockers, all accepted): (1) split pairs of articles were the wrong unit, nearly all different (12.7 million pairs on JNJ 2021-04-13), while the failure that matters is a story taking two of the 15 slots: split rows are now pairs of chosen events; (2) the article-pair pool could not be enumerated: gone with (1); (3) the AI sees at most 25 headlines an event, 14% of joins on JNJ 2021-04-13: merge rows are stratified into shown and the rest. Suggestions taken: a `themed` stratum (15% of joins on that run, not "few"), five seed headlines for the labeller, pool concentration in the report, the overlap note, and the retune trigger fixed before the draw.
- **Professor** (sound; one blocker, accepted): the rubric, with TDT's topic reading and worked examples, is written above before the draw. Suggestions taken: prevalence and PABAK beside kappa, distinct events per cell (design effect), the split rate named a lower bound, the URL-words era indicative. Not taken now: a human-labelled subset (owner time; the M5 precision check accepted two models), noted as a later ask.
- **Gatekeeper** (PR #864, first pass NO-GO on two doc-versus-code mismatches): the files list now names `domains/llm/`, and the report gives the theme-branch share per company as promised; the row estimate and the seed-headline wording corrected.
- **Product lead**: agrees, asked to name Q5's shocked range and Q6's grid news line as indirect users, and a team-sync entry with the two rates: both added.
