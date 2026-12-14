# Backlog #859: how often the news grouping splits or merges a story wrongly

Status: in progress (dec.14.2026). Branch `backlog-859-cluster-check`. From the dec.13.2026 scout run (#858, HLGD, NO-GO), where the analyst found that M5's promised check of event clustering was never delivered.

## Problem

M5 groups a company's matched articles into events with a single-pass rule (`domains/news/cluster.py`: join the most similar open event seen within 48 hours if title Jaccard ≥ 0.30, or ≥ 0.15 with 3 shared non-generic themes). `docs/designs/m5-news-ingestion.md` line 65 promised: "Step 5 reports from the hand-checked sample how many events are split or merged wrongly, and separately how many joins came from the theme branch." No design, build-plan or team-sync entry reports it. The thresholds were fixed before the real run and have never been scored against labels.

This matters because M6's AI reads the events, not the articles: each case gets the 15 largest events by source count with at least 2 sources still running in the case window (`domains/llm/extract.py`, `choose_events`). A wrong merge puts an unrelated headline into an event the AI classifies; a wrong split halves a story's source count, which can push it out of the 15 or under the 2-source floor.

This item measures and records a baseline. It changes no threshold and no stored event. A threshold change after it is a new version (M5 design, line 65).

## Plan

**Step 0. This doc and its review.** Explainer, analyst and professor; the product lead on *Product impact*. Exit: review recorded below.

**Step 1. Theme joins recorded per article.** `cluster.Event` gains `themed: set[str]`, the article ids that joined through the theme branch (`joined_by_themes` stays, equal to `len(themed)`). Nothing stored changes: `describe`, `run_events` and `rebuild` don't read it.

Tests (`tests/news/test_cluster.py`): the existing theme-join test also checks `themed`; the full-scan equivalence test compares `themed` too; `len(e.themed) == e.joined_by_themes` on the random set.

**Step 2. The draw (`domains/news/cluster_check.py`, command `python -m domains.news cluster-sample --seed N`).**

*Population: the events the AI reads.* For every stored event run whose stored parameters equal today's (`PARAMS`, the alias set's and the headline rule's hashes; runs on other parameters are skipped and counted), the run's articles are clustered again (as `rebuild` does, so theme joins are known; a run whose input or result no longer rebuilds is skipped and counted), and its events are chosen with M6's own `choose_events`. Two kinds of pairs:

- `merge` (a wrong merge): every article of a chosen event other than its first, paired with the event's first article (the one that opened it). Unit: one joined article, so a 400-article event weighs 399 rows, as it weighs in what the AI reads. Each row records whether the article joined through the theme branch.
- `split` (a wrong split): an article of a chosen event paired with an article of another event of the same run that was running in the case window (`last_seen` ≥ the window's start), seen within 48 hours of each other and sharing at least one title word after stop words and the company's own words are dropped (`cluster.tokens`). These are the pairs the rule could have joined; a split between articles with no shared word is out of its reach and not counted (said in the report).

A pair is kept once per kind (sorted article ids), whatever runs it appears in; the earliest run's grouping is used. Pairs are tagged by *era*: `url_words` when either article was first seen before 2019-10-01 (GDELT titles were URL words or empty before then, `m5-news-ingestion.md`), else `titles`.

*Draw.* Seeded (`random.Random(seed)`), from the pool sorted by (kind, ticker, article ids): per company and kind, 25 pairs from the `titles` era; and, pooled over companies, 15 per kind from the `url_words` era (all when fewer). About 430 rows. 40% of each stratum is marked for the second labeller. Rows go to `domains/news/cluster_sample.csv`, kept like `match_sample.csv`: a draw is added, never replaces another, and every draw is reported. Columns: `draw kind era ticker run_id event_a event_b article_a article_b seen_a seen_b title_a title_b url_a url_b jaccard themed label reason second_label second_reason`. The draw also writes the size of each stratum's pool, so rates can be read against it (`cluster_pool.csv`, one row per draw, kind, era, company).

Tests (`tests/news/test_cluster_check.py`, on an in-memory database built with the store's own writes): a merge pair for each joined article and none for a one-article event; an event outside the chosen set gives no pairs; a split pair needs a shared word and 48 hours, and never two articles of one event; a pair seen in two runs is kept once; era by first sighting; the same seed gives the same draw and another seed another; a draw is refused if its seed is already in the file; a run on other parameters is skipped and counted.

**Step 3. Scoring (`python -m domains.news cluster-report`).** Labels: `same` (both headlines report the same news story: the same happening, announcement or result), `different`, `unclear` (a headline too thin to tell, e.g. URL words). Per draw, kind, era and company, and pooled:

- wrong-merge rate = `different` ÷ (`same` + `different`) on `merge` rows; wrong-split rate = `same` ÷ (`same` + `different`) on `split` rows; each with its 95% Wilson interval (`report.wilson`); `unclear` counted beside.
- agreement between the two labellers on `same` against the rest: Cohen's kappa where a cell has 10 or more shared rows, raw agreement always (`report.cohen_kappa`, the rules of `m5-news-ingestion.md`, "Agreement"). Below 0.6 pooled, the sample goes to the owner as a decision card before the rates are read, as for match precision.
- theme branch: from the full population, joins through the theme branch ÷ all joins in the chosen events, per company; from the sample, the wrong-merge rate on themed rows (few; shown with its count).
- pool sizes beside the rates, and a pooled rate weighted by each company's pool (the strata are equal-sized, so the plain pooled share over-weights small companies).

No gate: the M5 design set none for clustering, and inventing one after seeing the data would be fitting the bar to the result. The report goes to `data/reports/news/cluster_check.md` and its numbers into this doc.

Tests: the rates and intervals on a hand-made labelled file; `unclear` left out of the rates and counted; an unlabelled draw is reported as pending, not scored; kappa only on cells of 10 or more; the pool-weighted pooled rate.

**Step 4. Labels and results.** Draw on the dec.10 snapshot (`warren-20261210T104556Z`), after `rebuild-events` passes on a sample of stored runs. First labeller: the `data-steward` agent (Sonnet) labels every row, with a one-line reason, seeing the two headlines, their URLs and times, never the kind, the run or the Jaccard. Second: the `analyst` agent (Opus, a different model) labels the marked 40% without seeing the first labels. Both get the same written rubric, kept in the doc. Labels are committed in `cluster_sample.csv`; the results table goes here. LLMs label text only (Decision 9); code computes every rate.

## Alternatives considered

- **Every within-event pair, not article-to-first.** Pairs grow with the square of event size, so one 400-article event would dominate the sample. Article-to-first asks the question the rule answers for each join (does this belong with the story it joined?) and weighs events by their articles, as the AI sees them. It misses a chain that drifts away from the first article but stays close to later ones; the event's words come from its first five articles only (`SEED_ARTICLES`), so drift is bounded, and a drifted article is still labelled `different` from the first, which counts it.
- **B-cubed or pairwise F1 on fully labelled events** (Bagga & Baldwin 1998; Amigó et al. 2009). Needs every article of a sample of events labelled into gold groups: far more labelling, and the gold grouping of a busy week is itself contested. Pair labels give the two rates the M5 design promised with one question per row.
- **A public labelled set (HLGD).** Rejected in #858: it scores paraphrase pairs, not Warren's union rule on GDELT titles.
- **Change the thresholds now.** Out of scope: this records the baseline the M5 design asked for first.

## Files to change

`domains/news/cluster.py` (Step 1), new `domains/news/cluster_check.py`, `domains/news/__main__.py` (two commands), new `domains/news/cluster_sample.csv` and `domains/news/cluster_pool.csv`, `tests/news/test_cluster.py`, new `tests/news/test_cluster_check.py`, this doc, and on merge `docs/versions.md`, `docs/build-plan.md` (M5 row note), `docs/team-sync.md`, and a line in `m5-news-ingestion.md` pointing here.

## Product impact

None on any screen or call the app reads: no field, code, text or number changes. Brief questions 10–15 (*Eventos*) are answered from the case library and past cases, not from these events; the events feed the AI's shock proposals (M6) behind the pipeline. The result tells both teams how much to trust an event's headline list and source count, which the app may show later beside a news shock; if the wrong-merge rate is high, that is a reason not to show event groupings to students as facts.

## Review

(Step 0, to be filled.)
