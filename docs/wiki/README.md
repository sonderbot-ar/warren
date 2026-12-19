# Warren wiki

Warren was a fundamentals and DCF research engine, built from oct.14 to dec.19.2026 mostly by Claude agent teams for its owner, Andrew (GitHub `sonderbot-ar/warren`, archived dec.19.2026). It was shut down on dec.19.2026. This folder is what is worth keeping from it.

## Warren on one page

- **What it was.** Give it one of eight large US companies and a date. It loads the company's SEC filings as they were known on that date, builds a five-year forecast and a DCF with every assumption sourced, reads that week's news (GDELT), lets an AI sort events and propose shocks in words, turns those words into numbers with tested code, runs a 10,000-sample Monte Carlo, and reports the forecast with a range and a trace of every number. It never predicted stock prices.
- **The question it was built to answer.** Does reading the news make a fundamentals forecast better? **Answer: not shown.** On 26 hand-picked cases (M8) and on 163 calendar-picked cases on 22 dates (M10), the news shocks cut forecast error by well under 1–2% on average, inside what chance gives. The baseline's own errors (several points, over 100% for Exxon in 2020) dwarf anything the news layer does.
- **What did work.** Point-in-time data that never leaks the future; runs that rebuild to the cent; an honest error range built from Warren's own past misses (covers about 83–85% of outcomes against an 80% target, on average, though not per company); pre-registered tests that told the truth; an AI that only labels and a calculator that counts.
- **Where it was going.** A teaching platform for finance schools in Latin America to replace the spreadsheet: a Spanish web app where every figure opens its source, formula and concept. One screen was built and approved (brief question 5: Apple's next four quarters of revenue with its range).
- **How it was built.** Elephant developers, fresh-context Goldfish reviewers, scouts, reporters and a front-end team, all Claude agents on schedules, merging on their own. 278 versions in about 9 weeks. After the big milestones landed (nov.17), the review loop mostly fed itself: about 170 patch versions of ever-smaller hardening. That is the main process lesson.

## Files

| File | What it holds |
|---|---|
| [01-project-and-decisions.md](01-project-and-decisions.md) | Goal and its history, timeline, the 13 design decisions and why, what was superseded |
| [02-architecture.md](02-architecture.md) | How the engine and app fit together, the invariants, data sources and their traps |
| [03-results.md](03-results.md) | What each milestone built and what it showed, numbers and bad news included |
| [04-lessons.md](04-lessons.md) | Lessons on finance and forecasting, on building with AI, and on running agent teams |
| [05-product.md](05-product.md) | The student app: audience, the question-sorting rule, the 15 questions, design principles, owner's taste |
| [06-reuse-and-open-questions.md](06-reuse-and-open-questions.md) | What to lift into a next project, and the open questions worth carrying |
| [appendix-agent-team-kit.md](appendix-agent-team-kit.md) | Verbatim copy of CLAUDE.md, the five skills and the 14 agent definitions that ran the team |

## Other things kept in the project files (not in this folder)

- `warren-data/`: the data snapshot (SEC filings, prices, GDELT records, every run, AI answer and simulation). Newest is `warren-20261219T205912Z` in three parts; restore by `cat`-ing the parts into one `.tar.gz` beside its `.json` manifest, then `python -m shared_kernel.snapshot restore --dir <folder>` from a checkout of the repo. About 3.3 GB in total.
- `demo-video/`: three demo videos from dec.19.2026 (student app, engine, how it was built) and an earlier 2-minute cut.
- `desk/`: HTML copies of the owner's desk (one entry and lesson per version). `desk.html` is the dec.07 copy with every milestone lesson; later entries are the `v0.10.*-desk-entry.html` files.
- `screens/`: screenshots of the three visual directions and the built first screen.
- `docs/`, `Warren — Structure Guide.pdf`: PDF exports of the structure guide and build plan.

The repository stays readable on GitHub as an archive: `docs/` (structure guide, build plan, versions, every design doc, product brief), the code and the tests.
