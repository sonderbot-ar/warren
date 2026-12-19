# Backlog #865: one story told twice in the events the AI reads

Status: stopped at design (dec.15.2026): a word rule between events is not precise enough, measured on stored runs. The owner chose a free local sentence model on dec.19.2026; the next run designs it (Where the work stopped). Branch `backlog-865-split-stories`. From the #859 check (`docs/designs/backlog-859-cluster-check.md`, Results).

## Problem

The #859 check measured how the news grouping (`domains/news/cluster.py`) does on the at most 15 events M6's AI reads per date (`extract.choose_events`). Wrong merges are rare (4% of headlines shown to the AI, all holding notices, which headline rule version 2 now drops, #867). Wrong splits are not: 26 of 160 nearby pairs of chosen events, in the titles era, are one story told twice (16%, Wilson 11–23%), above the 10% trigger fixed before that draw. J&J's break-up took two slots on 2021-11-12 ("Johnson & Johnson is splitting in 2" against "J&J plans to split into two public companies"); Coca-Cola's results took two or three on three dates. Different outlets word one announcement differently, so an article's title shares too few words with the other half's first five headlines to reach Jaccard 0.30.

A split costs the AI a slot (another story is pushed out of the 15) and halves the story's source count, which ranks events.

## What the labelled pairs say (draw 20261214, the tuning set)

Measured offline on the 160 titles-era split rows (26 `same`, 134 `different`), each event's words being the words of its first five headlines (the seeds the labeller saw), company words dropped (prototype, to be redone in code at Step 2):

| Event-to-event test | `same` merged (of 26) | `different` merged (of 134) |
|---|---|---|
| Jaccard of the two events' words ≥ 0.25 | 6 | 0 |
| overlap coefficient ≥ 0.35, plain words | 7 | 2 |
| overlap coefficient ≥ 0.30, light stemming and number words, ≥ 2 shared words | 13 | 7 |
| the same, holding notices left out (rule version 2) | 13 | about 1 (estimate, by reading the six notices) |

Six of the seven false merges at 0.30 are holding notices ("…sells shares of Procter & Gamble Company (NYSE:PG)"), which version 2 drops before grouping. The remaining `same` pairs are paraphrases with no shared content word ("defies sector struggles with strong profit growth" against "guides FY26 in line with estimates"): no word rule finds them.

So a word rule between whole events can fix about half of the splits without merging different stories; the rest needs meaning, not words (Alternatives).

## Plan (first try, not built: see Review and Second try)

**Step 0. This doc and its review.** Explainer, analyst and professor; the product lead on *Product impact*. Exit: review recorded below.

**Step 1. A story pass after grouping, as a new parameter version (`domains/news/cluster.py`).**

1. `story_words(event, words)`: the words of the event's first `SEED_ARTICLES` (5) titles, as `tokens` reads them (stop words and the company's alias words out), each then normalised by `light_stem`: a number 1–10 becomes its word ("2" → "two"); one suffix of `ing`, `ed`, `es`, `s` is cut when at least three letters remain, and then a doubled final consonant other than l, s, z is halved ("splitting" → "split", "shares" → "shar"). A word that becomes a stop word is dropped. This is a light inflectional stripper, close to step 1 of Porter (1980), stronger than Harman's S-stemmer (1991), which folds plurals only; Harman found stemming gives no significant gain in retrieval, but here it serves matching short titles. It only folds inflections, so "breaking" and "split" stay apart.
2. `same_story(a, b, params)`: true when the two word sets share at least `story_shared` (2) words and their overlap coefficient |A ∩ B| / min(|A|, |B|) (the Szymkiewicz–Simpson coefficient) is at least `story_overlap` (0.30). The overlap coefficient, not Jaccard, because a small event (two headlines) is compared with a large one (five), and Jaccard punishes the size gap.
3. `merge_stories(events, words, params)`: events in order of first sighting (then first article id); each joins the earliest earlier *story* whose span (its first to last sighting) comes within `window_hours` (48) of the event's span and whose words pass `same_story` with the event's; otherwise it starts a story. A story's words are its first event's story words and never grow, so one long story can't chain unrelated events (the same guard as `SEED_ARTICLES` for articles). The merged event holds every item of its events in time order; its tokens are the first event's; themes, `themed` and `joined_by_themes` are combined; it records how many events it merged (`merged`, in memory only). Its id is its first article's, as now, so `describe`, the stored fields and the event id rule are unchanged.
4. `cluster(items, words, params)` runs the story pass only when `params` holds `story_overlap`. `PARAMS_V1` is today's dict; `PARAMS` gains `story_overlap`, `story_shared` and `params_version: 2` only if Step 3's bar is met (until then `PARAMS` stays version 1). Every stored run keeps its own `params_json`, so `rebuild` reclusters it with its own parameters and all 203 stored runs rebuild unchanged. A run under version 2 gets a new run id, as any parameter change does.

Tests (`tests/news/test_cluster.py`): `light_stem` on the cases above and on words it must not touch ("news", "gas", "is"); `same_story` at the bar, below it, and with one shared word; two events within 48 hours that tell one story merge, a third story beside them does not; two events 49 hours apart don't; a story's words don't grow, so A–B–C chaining through B's words is refused; ids, `describe` and the first article are the earliest event's; any input order gives the same result (shuffle test, as today); `PARAMS_V1` gives exactly today's events on the random set; a stored version-1 run rebuilds after the change; a version-2 run rebuilds.

**Step 2. Scoring the story pass on labelled pairs (`domains/llm/cluster_check.py`, `python -m domains.llm cluster-stories`).**

1. `story_score(sample, aliases, rule, params)`: for each labelled split row in the titles era, the two events' seed headlines from the CSV, minus those `rule` drops (`about_headline`, by the row's company and each headline's date), as `story_words`; whether `same_story` holds. Per draw: `same` rows merged (splits fixed) and `different` rows merged (false merges), each with its Wilson interval; the URL-words era beside, indicative. Rows whose seeds the rule leaves empty are counted apart.
2. `cluster-sample --kinds split` draws split rows only (the per-company and URL-words sizes unchanged), so a fresh draw for validation costs no merge labels. `population` takes the parameters it reads runs under (default version 1, what every stored run carries).
3. `story_effect(conn, aliases, rule)`: on every stored run, what version 2 would change in the events the AI reads, nothing stored: chosen events before and after, chosen pairs merged, runs whose chosen stories change, and new events that gain a slot.

The CSV carries each event's first five headlines, the same seeds the story pass reads, so the offline score is the rule's real decision for the first-five seeds under version 1. Under version 2 a dropped notice lets a sixth headline into the seeds, which the CSV lacks; the score reads the seeds that remain (said in the results).

Tests (`tests/llm/test_cluster_check.py`): a hand-made labelled file gives the counts and intervals; a headline the rule drops leaves the score; an unlabelled draw is pending, not scored; `--kinds split` draws no merge row and keeps sizes; `story_effect` on the in-memory store counts a merged pair.

**Step 3. Held-out check, then the default.** Draw 20261215 (`cluster-sample --seed 20261215 --kinds split`), labelled under the #859 rubric word for word, by the `data-steward` agent (all rows) and the `analyst` agent (the marked 40%), neither seeing the other's labels or the rule's decision. LLMs label text only (Decision 9); code computes every rate.

The bar, fixed before the draw is labelled, on held-out titles-era rows under headline rule version 2: the story pass merges at least 30% of `same` pairs, and at most 2% of `different` pairs (the point rate; with about 130 rows, 2 of them). The thresholds (0.30, 2 shared) were set on draw 20261214 and are not changed after seeing draw 20261215. If the bar is met, `PARAMS` becomes version 2 (new event runs use it); if not, the code stays with `PARAMS` at version 1 and the result is reported. Either way the agreement between the two labellers is reported as in #859 (kappa with PABAK), with the same escalation rule.

**Step 4. Results.** The held-out score, the tuning score, `story_effect` on the stored runs, and what it means for the AI's events, in this doc.

## Alternatives considered

- **Meaning, not words: sentence embeddings from a small free local model** (e.g. a MiniLM sentence encoder, Apache 2.0). The remaining splits are paraphrases that share no content word, which only a model of meaning can join. It adds a large dependency (an ONNX or PyTorch runtime and a downloaded model) to CI and to every run, and installing it was not possible in this run. Filed as a backlog issue to score on the same two labelled draws.
- **Ask the AI to group the chosen events into stories.** One short call per date would likely fix most splits, but it costs money on every run and puts an AI step before the AI's own step; a cost needs the owner's card. Not now.
- **Lower the article-level Jaccard (0.30) or stem at article level.** It moves every article join, not only the chosen events; the #859 merge rows show merges are fine today, and a lower bar invites merges among short titles. The story pass leaves article joins untouched, so the measured 4% wrong-merge rate on shown headlines still holds for the parts.
- **Skip an overlapping candidate in `choose_events`** (option 3 in #865). It frees the slot but keeps the story's source count split, so the half that is kept may rank lower than it should, and the dropped half's headlines are lost to the AI. Merging keeps both.
- **Union-find over all pairs.** Chains through intermediate events; a story's fixed first-event words are the guard the article pass already uses.

## Files to change

`domains/news/cluster.py`, `domains/llm/cluster_check.py`, `domains/llm/__main__.py`, `domains/llm/cluster_sample.csv` and `cluster_pool.csv` (draw 20261215), `tests/news/test_cluster.py`, `tests/llm/test_cluster_check.py`, this doc; on merge `docs/versions.md`, `docs/team-sync.md`, a line in `m5-news-ingestion.md` (thresholds: a new version, with the reason) and the M5 row of `docs/build-plan.md`.

## Product impact

No screen, call, field, code or text the app reads changes. Brief Q5 (the shocked range on a run with a simulation) and Q6 (the track record's grid news line) read stored M6 shocks built on version 1 events; they are unchanged. If version 2 becomes the default, a news run for a new date gives the AI fewer, larger events (one story in one slot), and the brief's note that "one story can count twice" (added for #859) can say it happens about half as often. Stored backtest batches keep version 1; a new batch can't mix versions (`news_read` records the clustering parameters, #890), so moving the stored cases to version 2 joins the plan in #892 (AI cost, owner card first).

## Review

dec.15.2026, Step 0.

- **Analyst: NO-GO, two blockers, both accepted.** (1) The bar measured the wrong events: the pass merges every event of a run (about 6,275 a run, 1,786 with two or more sources), and `choose_events` (`domains/llm/extract.py:91-93`) then ranks the merged stories, so most events inside a chosen merged story were never chosen before (AAPL 2026-10-01: 133 of 142; MSFT 2025-05-15: 106 of 121; WMT 2025-11-15: 84 of 100). No split row of the CSV can see those merges; the precision bar must sit on a labelled sample of the merges the pass makes into chosen stories, as #859 did for merge rows. (2) Small events and template words make hub stories, and a story's span grew as events joined: on AAPL 2026-10-01 a story seeded by "Are you due £77 from Apple? … need to know" took four unrelated "need to know" events; on XOM 2026-08-01 "ExxonMobil misses Q2" took Imperial Oil's results and a dividend notice; on JNJ 2021-11-15 a court roundup bridged the baby-powder halt into the Oklahoma opioid story. Suggestions taken in the second try below: the best score wins (as `cluster` does for articles), the span is the first event's, `PARAMS_V1` must equal the stored dict byte for byte (all 203 stored runs carry one `params_json`, no `params_version`), and stored cases must keep version 1 so a reclassify can't pay for AI calls silently (`extract.py:265`, `:339`, `orchestration/nodes.py:286`, `news/__main__.py:93` call `run_events` with the default).
- **Professor: sound, no blockers.** Citations fixed above (the overlap coefficient is Szymkiewicz–Simpson; IIR 3.3.4 covers Jaccard only; the stemmer is close to Porter's step 1, not Harman's S-stemmer). Intervals beside every held-out point rate; the "about 1" marked an estimate. Idea kept for the next design: IDF-weighted overlap or TF-IDF cosine (Yang, Pierce & Carbonell 1998), so "split" counts for more than "results".
- **Explainer:** 13 points where a builder would guess, among them that `light_stem` as written turns "news" into "new" against its own test, an event with no story words, how the span grows, and the meaning of "version 2" (headline rule or parameters). Moot while the pass is not built; each goes into the next design.
- **Product lead:** agrees no screen changes; objects to "about half as often" before a held-out result (brief.md line 135 is reworded only from a measured rate), and asks that a run's clustering version be readable from its `params_json`. Both carried into the next design.

## Second try on stored runs (after the analyst's blockers)

Prototype only (no code committed), on stored runs rebuilt under headline rule version 2, read-only: only events with two or more sources take part; a story's span is its first event's; the best score wins; both events need at least four story words; the overlap coefficient at least 0.30 *and* Jaccard at least 0.15; template words (need, know, watch, why, here, what, how, best, buy, top, stock, share, trading, price, today, week, news, new, report, says, update, live) left out.

It fixes the stories the check found: J&J's break-up (2021-11-15) becomes one story of 11 events with 301 sources; Apple's $5.7 billion patent verdict (2026-10-01) one of 5; Apple Pay's India launch one of 11; Apple's new chief executive's overhaul one of 5; Coca-Cola's raised forecasts one each. But it still joins different stories: on AAPL 2026-10-01 a free Charlie Brown special and a Formula 1 stream ("free", "TV"), three different iPhone 18 items, two different apple-orchard pieces; on XOM 2026-08-01 Imperial Oil's results into Exxon and Chevron's profits; on KO 2026-08-01 a results preview into the results; on JNJ 2021-11-15 a baby-powder ruling into the opioid ruling, and a "what to watch today" market wrap into the break-up. By my reading (not labelled under the rubric, so indicative only) about 9 of some 70 joined events across four runs are another story: about 13%, far above the 2% bar this doc set. Different wordings of one story and different stories that share two topical words ("Apple TV", "quarterly profit") look the same to a word rule.

**Conclusion.** No word rule between events was found that fixes the splits at an acceptable cost in wrong merges, so nothing is built and `PARAMS` stays as it is. Fixing the splits needs meaning, not shared words.

## Where the work stopped

Waiting on the owner's choice (decision card, dec.15.2026), between:

1. **A free local sentence model** (a small open MiniLM-type encoder, Apache 2.0, run on the machine; no cost per run): group chosen events by meaning, scored on draw 20261214 and a held-out draw, with the precision bar on a labelled sample of the merges made into chosen stories. Needs a new dependency (an ONNX runtime and a downloaded model) in CI and every run; installing it in a cloud run was refused without the owner's approval.
2. **The AI groups each date's chosen events into stories**: one short call per date, a fraction of a cent with Haiku, on every news run from then on; costs money.
3. **Leave grouping as it is**: keep the note that one story can count twice (brief.md line 135), and revisit with #892.

**Owner's answer (dec.19.2026): option 1, the free local sentence model**, including installing its package and downloading the model. The next run writes that design on this branch; it must keep the model free (no paid service), pin the package and model versions, and keep CI able to run without the model download where it can. Originally: the next run starts from the owner's answer: option 1 or 2 gets its own design doc on this branch, using the review points above (best score, the first event's span, `PARAMS_V1` pinned, stored cases kept on version 1, the bar on merges into chosen stories).
