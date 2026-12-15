# Backlog #867: stock-holding notices no longer feed the news events

Status: in progress (dec.15.2026). Branch `backlog-867-holding-notices`. From the #859 check (PR #864, `docs/designs/backlog-859-cluster-check.md`, Results).

## Problem

M6's AI reads, for each case date, the 15 largest news events with two or more sources (`domains/llm/extract.py`, `choose_events`). The #859 check labelled the articles joined to those events (draw 20261214): all 19 wrong merges were templated *holdings notices*, headlines a financial-data site writes from a fund's 13F filing, such as "Sculati Wealth Management LLC Sells 372 Shares of Johnson & Johnson $JNJ", grouped with other notices. Notices from two outlets form an event with two sources, which can take one of the 15 slots, and a holder's trade says nothing about the company's revenue or margins.

The headline rule (M5 Step 6, `domains/news/headline_excludes.txt`) already drops some notices ("shares acquired by", "position in", "stake trimmed"), but only as fixed phrases. The common forms carry a number between the verb and "shares" ("Sells 372 Shares of", "Has $504,000 Stake in") or a passive verb the list doesn't hold ("Position Decreased by", "Stake Reduced by"), so they pass.

Terms. A *headline rule* decides which articles matched to a company feed its events (`matching.about_headline`); its hash is stored in every event run's parameters (`headlines_sha256`), and `rebuild-events` refuses a run whose rule changed. A *listing* is how a headline names the stock: an exchange marker such as "(NYSE:CAT)" or "$CAT", or the ticker as a word.

## Plan

**Step 0. This doc, and the evidence behind the phrases** (`/tmp` scripts, not kept; their results are below). On the dec.10 snapshot:

- *Labelled articles* (`domains/news/match_sample.csv`, 1,345 rows from the M5 draws): the phrases below catch 25 rows, 24 labelled `related` and 1 `not`; no `about` row is caught.
- *The #859 draw* (`domains/llm/cluster_sample.csv`): of the 19 merge rows labelled `different`, the phrases catch 18 (the 19th, "Exxon Mobil Co. (NYSE:XOM) to Issue Quarterly Dividend of $0.95", is not a notice); they catch one merge row labelled `same` (two notices from one fund).
- *Every passing headline* (228,719 articles passing rule version 1): 1,838 hit a trade phrase (0.1% of Apple's to 17.7% of P&G's). Read by hand, the hits without a listing are market news about a holder ("Berkshire Hathaway trims stake in Apple, buys Google", "Saudi PIF buys shares in Alphabet, Zoom and Microsoft", "Apple CEO Tim Cook Sells Shares Valued at About $88 Million"); with a listing they are templated notices. So a notice needs both.

**Step 1. Headline rule version 2** (`domains/news/matching.py`, new `domains/news/headline_notices.txt`).

1. `HEADLINE_RULE_VERSION` becomes 2; `HEADLINE_RULE_VERSIONS = (1, 2)`. `load_headline_rule(conn, aliases, version=2)` loads the notice phrases too; `version=1` returns exactly the rule and the hash version 1 stored (the same JSON: version, alias hash, excludes, names), so every stored run still rebuilds. An unknown version is refused.
2. `headline_notices.txt`: one phrase per line, words as `normalise` writes them; `<n>` stands for a number (`matching.NUMBER`: "1,873" is "1 873", "$41.66 Million" is "41 66 million", "$1.2M" is "1 2m"; URL words keep no digits, so a bare "million" counts); `a|b` for either word; `#` starts a comment. Four families: a holder buys or sells *N* shares; *N* shares in or of; has *N* stake in; the stock's stake, position or holdings moved *by* someone (passive); a holder cuts, raises, trims (and so on) its stake, position or holdings *in* (active). A line with no word, or an empty option, is refused with its line number.
3. `is_notice(rule, cik, title)`: a phrase matches as whole words in the normalised headline **and** the headline names the stock by a listing: `EXCHANGE_MARKER` on the raw headline ("(NYSE:CAT)", "(NASDAQ: AAPL)", "$JNJ"), or the company's own ticker as a word, also glued to "nyse"/"nasdaq" as URL words write it ("nasdaqaapl"). `about_headline` fails a notice. Version 1 has no phrases, so nothing is a notice under it.
4. The version 2 hash adds the phrase list and the company tickers, so any change to either is a new rule.

Tests (`tests/news/test_headlines.py`): 13 real notices fail (every family, numbers with commas, dollars and "Million", URL words with the ticker as a word or glued to the exchange); 7 headlines pass that have a trade but no listing (Berkshire, the Saudi fund, Tim Cook), the company as the actor ("Exxon raises stake in Guyana oil block"), a listing but no trade (Exxon's dividend, Caterpillar's expected sales), or another company's ticker; version 1 keeps its rule and its hash (computed as before) and passes a notice version 2 fails; a changed phrase list is a new hash; bad lines are refused.

Exit: the notice tests fail on `main` and pass on the branch.

**Step 2. Every stored run rebuilds under its own rule** (`domains/news/cluster.py`, `domains/news/__main__.py`).

`matching.headline_rules(conn, aliases)` gives every version's rule by hash. `cluster.rebuild` accepts that mapping and picks the run's own rule; a run whose hash no version gives is named ("headline rule changed: the run used a rule no version gives today"). `rebuild-events` passes the mapping. Nothing stored changes: version 1 runs stay version 1 runs.

Tests: a version 1 run and a version 2 run of the same day differ (the notice is an event under 1, not under 2) and both rebuild from the mapping; a version 1 run checked against version 2 alone is named as changed; a run with no rule still rebuilds; a hash missing from the mapping is named.

Exit: `python -m domains.news rebuild-events --all` on the snapshot: every stored run rebuilds (203 of 203 on `main`).

**Step 3. What the change does to the events the AI reads** (`domains/llm/cluster_check.py`, `python -m domains.llm rule-effect --from 1 --to 2`).

`cluster_check.rule_effect(conn, aliases, old, new)`, storing nothing: for every stored run made under `old` (the runs `population` reads), each company clustered once per rule and cut at each run's date, as #859 does. Per company: runs; events chosen under each rule; articles of the old chosen events; those `new` drops; old chosen events `new` drops more than half of; runs whose chosen stories change (compared on the articles both keep); new chosen events sharing no article with an old chosen one (a story that gains a slot). `cluster-sample` gains `--rule-version` (default 2), so a fresh #865 draw can read either.

Tests (`tests/llm/test_cluster_check.py`): a notice event from two outlets is chosen under version 1 and gone under version 2, and the counts say so; the same rule on both sides changes nothing; the commands default to version 2.

Exit: the effect table in Results.

**Not in this item.** No stored event run, AI answer, shock, simulation or backtest number changes. New event runs (the pipeline, `events`, `classify`) use version 2 from the merge; a pipeline run on a date already stored under version 1 therefore makes a new event run, and if it is not offline its AI steps call the model again (about 4 cents a date on M7's measure). The M8 and M10 batches reproduce from their stored runs, so none is re-run here. Re-running the AI on version 2 events for the 26 cases, and a fresh #859-style draw under version 2, are follow-ups (issue).

## Alternatives considered

- **Add plain phrases to `headline_excludes.txt`.** The common forms carry a number in the middle ("Sells 372 Shares of"), which fixed phrases can't hold without listing every number. It would also change version 1's hash, so the 203 stored runs would stop rebuilding.
- **Phrases alone, no listing.** Drops the market news about a holder found in the scan (Berkshire trimming Apple, the Saudi fund, executives' sales), and would drop "Exxon raises stake in Guyana oil block", the company acting. The listing is what the templates share.
- **A filter in `choose_events` instead of the headline rule** (#865's option 3, applied to notices). The notices would still be grouped and counted in coverage, and still drawn into precision samples; the rule is where M5 put boilerplate.
- **A model classifier for notices.** The template is regular; a phrase list is cheaper, deterministic and testable, as M5 Step 6 chose.
- **Re-make every stored run under version 2.** Would break the link between stored AI answers and the events they read; storing nothing and measuring the effect keeps every reproduce check.

## Files to change

- `domains/news/matching.py`: rule versions, `NUMBER`, `EXCHANGE_MARKER`, `load_notices`, `is_notice`, `headline_rules`.
- `domains/news/headline_notices.txt` (new).
- `domains/news/cluster.py`: `rebuild` takes the rules by hash.
- `domains/news/__main__.py`: `rebuild-events` passes them.
- `domains/llm/cluster_check.py`: `rule_effect`; `domains/llm/__main__.py`: `rule-effect`, `cluster-sample --rule-version`.
- Tests: `tests/news/test_headlines.py`, `tests/llm/test_cluster_check.py`.
- `docs/designs/m5-news-ingestion.md`: a line under Step 6 naming version 2.

## Product impact

None today. No brief question, call, field, code, text or number the app reads changes: Q5's shocked range and Q6's grid news line (the brief's "When one news story counts twice" note, v0.10.141) read stored runs and stored AI shocks, all made under version 1. A news run made for a new date after the merge reads events built without holdings notices: the events' fields and codes are unchanged, there are fewer filler events among the 15 the AI reads. The brief's note on news events need not change; it may add that holdings notices are left out from this version.

## Review

(pending)

## Results

(pending)
