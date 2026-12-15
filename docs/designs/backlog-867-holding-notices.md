# Backlog #867: stock-holding notices no longer feed the news events

Status: merged (dec.15.2026) as v0.10.148, PR #888 (merge `1852c0c`), after CI and a gatekeeper GO. Branch `backlog-867-holding-notices`. From the #859 check (PR #864, `docs/designs/backlog-859-cluster-check.md`, Results).

## Problem

M6's AI reads, for each case date, the 15 largest news events with two or more sources (`domains/llm/extract.py`, `choose_events`). The #859 check labelled the articles joined to those events (draw 20261214): all 19 wrong merges were templated *holdings notices*, headlines a financial-data site writes from a fund's 13F filing, such as "Sculati Wealth Management LLC Sells 372 Shares of Johnson & Johnson $JNJ", grouped with other notices. Notices from two outlets form an event with two sources, which can take one of the 15 slots, and a holder's trade says nothing about the company's revenue or margins.

The headline rule (M5 Step 6, `domains/news/headline_excludes.txt`) already drops some notices ("shares acquired by", "position in", "stake trimmed"), but only as fixed phrases. The common forms carry a number between the verb and "shares" ("Sells 372 Shares of", "Has $504,000 Stake in") or a passive verb the list doesn't hold ("Position Decreased by", "Stake Reduced by"), so they pass.

Terms. A *headline rule* decides which articles matched to a company feed its events (`matching.about_headline`); its hash is stored in every event run's parameters (`headlines_sha256`), and before this item `rebuild-events` refused any run whose hash differed from today's rule. A *listing* is how a headline names the stock: the company's own ticker, which "(NYSE:CAT)" and "$CAT" become once normalised ("nyse cat", "cat"), glued to the exchange in URL words ("nysecat"), or alone as a word. Another company's ticker is not this company's listing. A *notice* here is a templated headline reporting a trade in the stock by a holder (from a 13F filing) or by an insider (from a Form 4 filing). The policy: both are dropped when templated, because neither says anything about revenue or margins (Blankespoor, deHaan & Zhu 2018 show automated articles restate filings without new information; a 13F comes up to 45 days after the quarter, Tetlock 2011 on stale news); the same trade reported as a story without the ticker ("Tim Cook Sells Shares Valued at About $88 Million") is kept, as it was.

## Plan

**Step 0. This doc, and the evidence behind the phrases.** Counted with `/tmp` scripts that call the branch's own `is_notice` and `about_headline` on the dec.10 snapshot (`warren-20261210T104556Z`, restored into `data/warren.db`); the effect table in Results comes from the committed `rule-effect` command. Final list (after the design review):

- *Labelled articles* (`domains/news/match_sample.csv`, 1,345 rows from the M5 draws 20261030 and 20261031): the rule catches 24 rows, all labelled `related`; no `about` row is caught.
- *The #859 draw* (`domains/llm/cluster_sample.csv`, draw 20261214): of the 19 merge rows labelled `different`, it catches 18 (the 19th, "Exxon Mobil Co. (NYSE:XOM) to Issue Quarterly Dividend of $0.95", is not a notice); it also catches 2 merge rows labelled `same` (two notices of one fund's trade), and none of the other 269 `same` rows.
- *Every passing headline* (228,719 articles passing rule version 1): 1,893 are caught, from 0.1% of Apple's to 18.4% of P&G's (AAPL 125, CAT 181, JNJ 331, KO 212, MSFT 129, PG 340, WMT 261, XOM 314). A random 100 of them (seed 20261215) read by hand: 100 are holder or insider notices (Wilson 95% 96–100%).
- *Without a listing* the trade phrases also hit 57 headlines in the first scan; read by hand, they are market news about a holder ("Berkshire Hathaway trims stake in Apple, buys Google", "Saudi PIF buys shares in Alphabet, Zoom and Microsoft"), executives' sales told as stories, or another company's stock (Apple Hospitality REIT, J&J Snack Foods). So a notice needs both.

**Development data, not a test.** The phrases were written from draw 20261214 and the first population scan, and the listing condition from the same scan; the analyst's review added four families from a scan of the same database. All of these numbers are in-sample and optimistic, as M5 Step 6 said of its first draw. The match sample is the only check the phrases were not written from, and holds only 24 notices. The test of record is a fresh #859-style draw under version 2 (`cluster-sample --rule-version 2 --seed N` once version 2 runs exist), filed as a follow-up with #865.

**Step 1. Headline rule version 2** (`domains/news/matching.py`, new `domains/news/headline_notices.txt`).

1. `HEADLINE_RULE_VERSION` becomes 2; `HEADLINE_RULE_VERSIONS = (1, 2)`. `load_headline_rule(conn, aliases, version=2)` loads the notice phrases too; `version=1` returns exactly the rule and the hash version 1 stored (the same JSON: version, alias hash, excludes, names), so every stored run still rebuilds. An unknown version is refused (`ValueError`).
2. `headline_notices.txt`: one phrase per line, words as `normalise` writes them; `<n>` stands for a number (`matching.NUMBER`: "1,873" is "1 873", "$41.66 Million" is "41 66 million", "$1.2M" is "1 2m"; URL words keep no digits, so a bare "million" counts); `a|b` for either word; `#` starts a comment. Six families, as the file lists them:
   - a holder buys, sells, acquires, purchases or adds *N* shares; *N* shares in (as in "18,638 Shares in Caterpillar ... Purchased by");
   - an insider sells or buys *N* in stock ("Insider Sells $7,797,194.30 in Stock"); "insider selling", "insider buying", "insider sells" and the like;
   - has *N* stake, position or holdings in;
   - largest position or holding ("... is Beaton Management's 5th Largest Position");
   - the stock's stake, position, holdings or shares reduced, decreased, increased, raised, lowered, trimmed, boosted, cut, lifted, grown, upped, lessened, sold, bought, acquired or purchased *by* someone (passive);
   - a holder cuts, lowers, trims, raises, boosts, increases, grows, lifts, reduces, decreases or ups (its or their) stake, position or holdings *in* (active).

   "*N* shares of" alone is not a phrase, so a buyback ("Caterpillar (NYSE:CAT) to repurchase 20 million shares of stock") passes. A line with no word, or an empty option, is refused with its line number (`AliasError`).
3. `is_notice(rule, cik, title)`: a phrase matches as whole words in the normalised headline **and** the headline carries the company's own ticker as a word, alone or glued after "nyse" or "nasdaq" (URL words: "nasdaqaapl"). A ticker shorter than two letters never counts (none in the universe; `KO` and `PG` are the shortest). `about_headline` checks the boilerplate phrases, then the notice, then the company's name; any failure fails the headline. Version 1 has no phrases, so nothing is a notice under it.
4. The version 2 hash adds the phrase list and the company tickers, so any change to either is a new rule.

Tests (`tests/news/test_headlines.py`, `test_holdings_notices_fail`, `test_headlines_without_both_a_trade_and_a_listing_still_pass`, `test_version_1_keeps_its_rule_and_its_hash`, `test_a_notice_phrase_change_is_a_new_hash`, `test_a_notice_line_without_a_word_or_with_an_empty_option_is_refused`): 18 real notices fail (every family, numbers with commas, dollars and "Million", URL words with the ticker as a word or glued to the exchange, the review's "largest position", "lessened" and Form 4 shapes); 11 headlines pass that have a trade but no ticker (Berkshire, the Saudi fund, Tim Cook), the company as the actor without its ticker ("Exxon raises stake in Guyana oil block"), a ticker but no trade (Exxon's dividend, Caterpillar's expected sales), another company's ticker (J&J selling CVRx shares) or a buyback; version 1 keeps its rule and its hash (computed as before) and passes a notice version 2 fails; a changed phrase list is a new hash; bad lines are refused.

Exit: the notice tests fail on `main` and pass on the branch.

**Step 2. Every stored run rebuilds under its own rule** (`domains/news/cluster.py`, `domains/news/__main__.py`).

`matching.headline_rules(conn, aliases)` gives every version's rule by hash. `cluster.rebuild` accepts that mapping and picks the run's own rule; a run whose hash no version gives is named ("headline rule changed: the run used a rule no version gives today"). `rebuild-events` passes the mapping. Nothing stored changes: version 1 runs stay version 1 runs.

Tests: a version 1 run and a version 2 run of the same day differ (the notice is an event under 1, not under 2) and both rebuild from the mapping; a version 1 run checked against version 2 alone is named as changed; a run with no rule still rebuilds; a hash missing from the mapping is named.

Exit: `python -m domains.news rebuild-events --all` on the snapshot: every stored run rebuilds (203 of 203 on `main`).

Limit (analyst): version 1 is rebuilt from today's `headline_excludes.txt`, `headlines.csv` and aliases. It reproduces only while those stay as they are; the hash check names a change but cannot bring the old rule back. Those files are versioned in git, and a change to them is already a new hash (M5 Step 6).

**Step 3. What the change does to the events the AI reads** (`domains/llm/cluster_check.py`, `python -m domains.llm rule-effect --old-version 1 --new-version 2`).

`cluster_check.rule_effect(conn, aliases, old, new)`, storing nothing: for every stored run made under `old` (the runs `population` reads), each company clustered once per rule and cut at each run's date, as #859 does. Per company: runs; events chosen under each rule; articles of the old chosen events; those `new` drops; old chosen events `new` drops more than half of; runs whose chosen stories change (compared on the articles both keep); new chosen events sharing no article with an old chosen one (a story that gains a slot). `cluster-sample` gains `--rule-version` (default 2), so a fresh #865 draw can read either.

Tests (`tests/llm/test_cluster_check.py`): a notice event from two outlets is chosen under version 1 and gone under version 2, and the counts say so; the same rule on both sides changes nothing; the commands default to version 2.

Exit: the effect table in Results.

**Mixing rule versions (analyst).** `propose.latest_event_run` takes each case's newest classified event run. If some cases are classified again on version 2 events and others not, an M8- or M10-style batch would mix versions without saying so. Rule: a backtest or forecast-error comparison reads one headline rule version; a batch that would mix them must name the versions it holds. Recording the version beside each scored result is a follow-up issue; no batch is re-run here, so nothing mixes today.

**Known limits.** A company acting on another company's stock, reported in the template style with its own ticker ("Exxon Mobil (NYSE:XOM) Raises Stake in ..."), would be dropped; none was found among the caught headlines (the analyst's grep found no buyback or company-acting headline). Congressional trade notices ("Rep. Bruce Westerman Sells Off The Procter & Gamble Company (NYSE:PG) Shares", "Rep. Jefferson Shreve Buys Exxon Mobil Co. (NYSE:XOM) Stock") still pass: the words between the verb and "shares" or "stock" vary, and a phrase list can't hold them without catching real news; follow-up issue.

**Not in this item.** No stored event run, AI answer, shock, simulation or backtest number changes. New event runs (the pipeline, `events`, `classify`) use version 2 from the merge; a pipeline run on a date already stored under version 1 therefore makes a new event run, and if it is not offline its AI steps call the model again (about 4 cents a date on M7's measure). The M8 and M10 batches reproduce from their stored runs, so none is re-run here. Re-running the AI on version 2 events for the 26 cases, and a fresh #859-style draw under version 2, are follow-ups (issue).

## Alternatives considered

- **Add plain phrases to `headline_excludes.txt`.** The common forms carry a number in the middle ("Sells 372 Shares of"), which fixed phrases can't hold without listing every number. It would also change version 1's hash, so the 203 stored runs would stop rebuilding.
- **Phrases alone, no listing.** Drops the market news about a holder found in the scan (Berkshire trimming Apple, the Saudi fund, executives' sales), and would drop "Exxon raises stake in Guyana oil block", the company acting. The listing is what the templates share.
- **Any company's exchange marker as the listing** (the first draft). Drops "Johnson & Johnson Sells 52,332 Shares of CVRx (NASDAQ:CVRX) Stock", where J&J acts (explainer and analyst). The company's own ticker is what a notice about its stock carries.
- **A filter in `choose_events` instead of the headline rule** (#865's option 3, applied to notices). The notices would still be grouped and counted in coverage, and still drawn into precision samples; the rule is where M5 put boilerplate.
- **A model classifier for notices.** The template is regular; a phrase list is cheaper, deterministic and testable, as M5 Step 6 chose.
- **Re-make every stored run under version 2.** Would break the link between stored AI answers and the events they read; storing nothing and measuring the effect keeps every reproduce check.

## Files to change

- `domains/news/matching.py`: rule versions, `NUMBER`, `load_notices`, `is_notice`, `headline_rules`.
- `domains/news/headline_notices.txt` (new).
- `domains/news/cluster.py`: `rebuild` takes the rules by hash.
- `domains/news/__main__.py`: `rebuild-events` passes them.
- `domains/llm/cluster_check.py`: `rule_effect`; `domains/llm/__main__.py`: `rule-effect`, `cluster-sample --rule-version`.
- Tests: `tests/news/test_headlines.py`, `tests/llm/test_cluster_check.py`.
- `docs/designs/m5-news-ingestion.md`: a line under Step 6 naming version 2.

## Product impact

None today. No brief question, call, field, code, text or number the app reads changes: Q5's shocked range and Q6's grid news line (the brief's "When one news story counts twice" note, v0.10.141) read stored runs and stored AI shocks, all made under version 1. A news run made for a new date after the merge reads events built without holdings notices: the events' fields and codes are unchanged, there are fewer filler events among the 15 the AI reads. The brief's note on news events need not change; it may add that holdings notices are left out from this version.

## Review

Design review dec.15.2026: explainer, analyst and professor in parallel. The product lead was not asked: the product impact is none (nothing the app reads changes).

- **Analyst: go with changes.** Blocker 1, templated families that pass and already sit in stored chosen events: "... 's Nth Largest Position" (92 titles), the passive verb "lessened", congressional trades. Taken for the first two (new lines, tests with the analyst's titles); congressional trades left as a known limit with a follow-up (the words between verb and stock vary). Blocker 2, insider (Form 4) notices handled unevenly ("EVP Sells 59,397 Shares" caught, "Insider Sells $7,797,194.30 in Stock" missed): taken, the policy is stated in Terms and the dollar form is a family. Ideas taken: the Berkshire claim corrected (a Berkshire headline with "(AAPL)" is caught); own ticker only (the CVRx headline); the reproducibility limit of version 1; the mixing rule. Idea filed: record the rule version beside scored results.
- **Professor: accept with changes, no blockers.** Taken: sources for the policy (Blankespoor, deHaan & Zhu 2018; Tetlock 2011; Boudoukh, Feldman, Kogan & Richardson 2019 classify news into identified events and leave the rest out); the development-data caveat with a fresh draw as the test of record; the hand-read counts (100 of 100, Wilson 96–100%); a buyback with a listing passes ("*N* shares of" removed as a phrase), tested. The insider sale told as a story without the ticker is kept on purpose (Terms). Ideas for the lesson: cite the relevance-filtering literature.
- **Explainer:** restated the design correctly. Blocker (the doc said four families and a narrower stake line than the file): fixed, the six families are listed as the file has them. Taken: terms (listing names the company's own stock), where the counts came from, the order of checks in `about_headline`, the error types, that rebuild used to refuse any changed rule, the test names. Not taken: defining `population`, `cluster-sample` and the brief's questions inside this doc, which link to the docs that define them. On the model calls a version 2 pipeline run makes: the M7 pipeline already calls the model for any new event run (with its token budget), as after any news download; this item spends nothing itself and starts no run.

## Results

`python -m domains.llm rule-effect --old-version 1` on the dec.10 snapshot (all 203 stored event runs, every one made under version 1; nothing stored):

| | Runs | Chosen events, v1 | Chosen events, v2 | Articles in v1's chosen events | Of them notices | v1 chosen events mostly notices | Runs whose chosen stories change | New stories given a slot |
|---|---|---|---|---|---|---|---|---|
| AAPL | 25 | 375 | 375 | 11,535 | 0 | 0 | 0 | 0 |
| CAT | 24 | 130 | 119 | 601 | 43 | 12 | 10 | 0 |
| JNJ | 26 | 263 | 241 | 6,904 | 55 | 22 | 9 | 1 |
| KO | 25 | 270 | 269 | 1,434 | 17 | 6 | 4 | 5 |
| MSFT | 26 | 390 | 390 | 8,107 | 0 | 0 | 0 | 0 |
| PG | 25 | 110 | 82 | 435 | 104 | 27 | 9 | 0 |
| WMT | 26 | 390 | 390 | 9,160 | 11 | 2 | 1 | 2 |
| XOM | 26 | 325 | 313 | 2,473 | 99 | 18 | 9 | 4 |
| All | 203 | 2,253 | 2,179 | 40,649 | 329 | 87 | 42 | 12 |

Read: 87 of the 2,253 events the AI read (3.9%) were mostly notices, a quarter of P&G's (27 of 110) and about one in eight of Caterpillar's and J&J's. Version 2 removes them; 42 of 203 dates read a different set of stories. Few real stories gain a slot (12), because on most of the affected dates fewer than 15 events have two sources: the notice event's slot is simply left empty, so the AI reads fewer, cleaner events. Apple and Microsoft are untouched (their notices rarely reach two sources inside a chosen event). No stored run, AI answer or number changed.

Exit of Step 2: `python -m domains.news rebuild-events --all` on the dec.10 snapshot with the branch's code: "203 of 203 event runs rebuilt: same events; 0 differ" (30 minutes).

Gatekeeper (PR #888): GO. 4252 passed, 10 skipped, ruff clean; version 1's hash equals `main`'s (`462b07b1…`, the only one in the stored runs); the notice tests fail on `main` and pass on the branch. Ideas filed as #889 (fresh draw, congressional trades) and #890 (record the rule version beside scored results; pin version 1's hash; precompile the patterns).
