# CLAUDE.md

Guidance for Claude Code and any other coding assistant working in this repository.

## Read first

1. `docs/structure-guide.md`: what Warren is, and every design decision with its status (Accepted, Under review, Superseded, Out of scope). Source of truth for decisions.
2. `docs/build-plan.md`: the Phase 1 milestones, their order, tasks and exit criteria. Source of truth for sequencing and status.

If the two disagree, the Structure Guide wins on decisions and the Build Plan wins on sequencing.

## How Warren is built (since oct.30.2026)

Warren is built by Claude agent teams that plan, review, merge and report on their own (Structure Guide Decision 10). The owner sets the goal, answers decision cards and reads reports. The owner no longer approves plans or merges PRs, and there is no "go M<n>" trigger.

**Teams**

- **Elephant (developers).** One long-running thread per track (a milestone, or a backlog item). It writes the design doc, the code and the tests, opens the PR, fixes failing checks and merges.
- **Goldfish (reviewers).** Subagents that start with no memory of the design discussion and see only the design doc or the PR. Roles: *explainer* (restates the design to prove it is clear), *analyst* (would a practitioner compute it this way, where does it break on real companies), *professor* (is the method defensible in the literature, can a student learn from it), *gatekeeper* (final go or no-go). Every objection cites a test, a file and line, a filing, a source or a doc section.
- **Front-end team (product).** Builds the student web app (run locally first, hosted later) and owns the product decisions that shape the engine (Structure Guide Decision 13): which questions Warren must answer, the literal vs hypothetical rule and what each returns, language and audience. Every UX and UI choice goes through it. The two teams talk through `docs/team-sync.md`. It files what it needs from the engine as issues labelled `backlog` and `front-end`; engine Elephants build them. It never edits engine code. Product brief now (F1); screens after M10 (F2). Unlike the engine team, it gets the owner's sign-off on what students see (the brief, the design principles, the visual direction, each screen's mockup and built screen), reports on a studio page, and records the owner's taste in `docs/product/owner-notes.md` (owner, nov.03.2026).
- **Reporters.** Write the desk entry and the lesson for each merged version, on a lighter model.
- **Scouts (research).** Search GitHub and Hugging Face for open-source repos and models that could help Warren (Structure Guide Decision 12): four in parallel at kickoff, then one every 3 days, at most 5 candidates per run, filed as issues labelled `scout`. The Goldfish `analyst` and `gatekeeper` judge each on paper; a GO from both adds the `backlog` label. Scouts never change code.

**The loop, for each item**

1. **Pick.** Read the entries in `docs/team-sync.md` added since your last run, and any open issue labelled `front-end`. Then take the next milestone in the Build Plan whose dependencies are Done, or the next backlog issue. Independent milestones (e.g. M3, M4, M5) may run as parallel tracks.
2. **Design doc.** On the track branch, in `docs/designs/<milestone>-<short-name>.md`: problem, plan as numbered steps (Step 0, Step 1, …) with tests and an exit criterion, alternatives considered, files to change, and *Product impact* (engine) or *Engine needs* (front-end) as `docs/team-sync.md` says.
3. **Design review.** Explainer, analyst and professor review in parallel, plus the other team's lead on the *Product impact* or *Engine needs* section. The Elephant accepts, rejects with a reason, or escalates.
4. **Escalate only on a trigger** (below). Otherwise continue without waiting.
5. **Build.** One focused commit per step, tests with every step. Open a PR to `main`.
6. **PR review.** CI must be green. The gatekeeper gives go or no-go; a no-go goes back to step 5. New ideas become GitHub issues labelled `backlog`, not additions to the PR.
7. **Merge, record, report.** Merge to `main` with a merge commit (so each step's commit stays visible), add the version to `docs/versions.md` (one minor version per milestone, patch versions for backlog items and front-end items, each with its merge commit), update the Build Plan status, add an entry to `docs/team-sync.md` (what changed and its effect on the other team), and post the desk entry and the lesson.

**What goes to the owner (decision card with a recommendation)**

- Any change to the Phase 1 goal, the company universe, or what is in or out of Phase 1.
- Changing or dropping an Accepted decision in the Structure Guide, or adding a new decision.
- Anything that costs money (paid API keys or services). Default is free tools only.
- Front-end sign-off points (the `warren-front-end` skill): the brief, the design principles, the visual direction, and each screen's mockup and built screen.
- Anything that cannot be undone: rewriting `main`'s history, force-pushing to `main`, deleting branches with unmerged work, making the repository public.

Work on other tracks continues while a card waits.

## Standing rules

- Warren analyses fundamentals. It never predicts stock prices.
- LLMs never produce financial numbers. They propose structured assumptions; deterministic, tested code (`financial_math.py`) computes every number.
- Every data query that feeds an analysis is point-in-time (`as_of`), so nothing uses information that was not public yet.
- Everything stays in this repository. Create as many branches as needed: `m<n>-<short-name>` for milestones, `backlog-<issue>-<short-name>` for backlog items.
- **Never merge with a failing check.** CI (`.github/workflows/tests.yml`: ruff, mypy and pytest) must pass. mypy reads the scope in `pyproject.toml` `[tool.mypy]`, which only grows (backlog #905). Never skip, disable or weaken a test to get green.
- A bad merge is undone with a revert PR, never by rewriting history.
- The invariants are tests: runs reproduce to the cent from stored assumptions, no data after `as_of`, property tests on `financial_math.py`. A change that needs to relax one is a decision for the owner.

## Data on cloud runs (owner, oct.31.2026)

`data/` is git-ignored, so a cloud machine starts empty, and a full rebuild takes about 2.5 hours (mostly GDELT news). Never rebuild when a snapshot exists:

1. Before any step that needs data: `python -m shared_kernel.snapshot restore --dir /mnt/project-files/warren-data/`. It checks the SHA-256, unpacks into `data/` and applies newer migrations. Then run the reproduce checks the step relies on (`python -m domains.analysis reproduce --all`, `python -m domains.news rebuild-events` on a stored run) before trusting it.
2. Only if there is no snapshot, or it fails: rebuild (fundamentals `ingest --all`, market `load`, news `ingest --all-cases`, `events --all-cases`), or only the part that is missing.
3. After a run adds data worth keeping (new ingests, LLM answers, runs, simulations): `python -m shared_kernel.snapshot save --dir /mnt/project-files/warren-data/`. It keeps the newest two.

The snapshot holds public data only (SEC filings, market prices, GDELT records) and Warren's own outputs; never a key. It stays in the project's shared files, not in git.

## Skills and where the team runs

The team's procedures are skills in `.claude/skills/`: `warren-run-track` (the Elephant loop), `warren-goldfish-review` (the reviewers), `warren-desk-report` (desk entry, lesson, weekly digest), `warren-scout` (research scouts and their paper review) and `warren-front-end` (the front-end team). They load in Claude Code wherever the repo is open: cloud sessions, scheduled runs, or the owner's VS Code. Local runs read `SEC_USER_AGENT` from `.env`; cloud runs read it from the environment. It is never committed.

The team's members are defined agents in `.claude/agents/`, each with its own model and only the tools its job needs:

| Agent | Model | Tools | Job |
|---|---|---|---|
| `track-lead` | Opus | all | Elephant: runs one track from design doc to merge |
| `test-writer` | Sonnet | read, edit, shell | Tests for a step, under `tests/` only |
| `analyst` | Opus | read, read-only DB, web | Goldfish: practitioner check on real companies |
| `professor` | Opus | read, web | Goldfish: literature and teachability |
| `explainer` | Haiku | read | Goldfish: restates the design, lists its gaps |
| `gatekeeper` | Opus | read, shell, web fetch, GitHub PR and release read | Goldfish: final GO or NO-GO |
| `data-steward` | Sonnet | read, shell | Ingests and data quality reports |
| `case-librarian` | Sonnet | read, edit, shell, web | Sources and rows for the M3 case library |
| `reporter` | Sonnet | read, git, web | Desk entry, lesson, weekly digest |
| `triager` | Haiku | GitHub issue tools | Turns review notes into `backlog` issues |
| `scout` | Haiku | read, web, GitHub search | Research: finds open-source repos and models, checks licence and upkeep |
| `product-lead` | Opus | all | Front-end Elephant: runs one front-end track (product brief, web app); never edits engine code |
| `student-reviewer` | Sonnet | read | Goldfish: reads the brief or a screen as a finance student in Latin America |
| `design-critic` | Opus | read, shell (screenshots) | Goldfish: judges mockups and screens for clarity, polish and accessibility before the owner sees them |

Tools named `mcp__github__*` assume the GitHub MCP server is registered as `github`. Add an agent when a job recurs and needs different tools or a different model, not for each task.

## Reports for the owner

- **The desk:** one entry per merged version, newest first: what changed from the previous version and why it is better, the evidence (tests, reproduce check, from M3 on forecast error against the baseline), open arguments from the review, decisions waiting.
- **Lesson:** one page per version, teaching the version's concepts as they appear together in the code, with why they suit Warren or not.
- **Weekly digest:** versions shipped, what is next, anything waiting on the owner.

**Email.** The owner asked (oct.30.2026) to get these by email too. Gmail is connected with send access. Send with the Gmail send tool, in plain text, to the owner's account email (the one Claude Code shows for the session's user, never written in this repo), and to no one else. Never read the inbox. If the tool is missing, say so in the run summary and carry on.

- Each desk entry, once it is published: subject "Warren desk: v<version> shipped (<headline>)". Include the entry's text and the desk link.
- Each weekly digest: subject "Warren weekly digest: <date>".
- Each roadblock that needs the owner (a decision card, a blocked host, a missing key or connector, usage limits stopping the work): subject "Warren: need you: <one-line ask>". Open with exactly what the owner must do and include a link. Send one email per roadblock, not one per run.

Lay language, short sentences, no code names in the body, bad news said straight; casual language and the odd swear word are fine when they help. The owner reads reports, not code. Full rules: the Voice section of `warren-desk-report`.

## Keeping the docs current

- The Markdown files in `docs/` are the only editable copies. PDFs are exports and are never edited.
- When a design decision is made, changed or dropped, update `docs/structure-guide.md`: edit the decision's section and add or update its row in the decision log with a date and status. Superseded decisions stay listed.
- Update a milestone's status in `docs/build-plan.md` (Section 2) when it starts ("In progress"), when its PR is open, and when it is merged ("Done").
- Commit doc changes with the code change they describe, or on their own, never silently.
