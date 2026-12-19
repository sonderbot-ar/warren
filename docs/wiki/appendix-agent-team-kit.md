# Appendix: the agent-team kit, verbatim

Copied unchanged on dec.19.2026 from the archived repo `sonderbot-ar/warren` at commit `85e5900`: `CLAUDE.md`, the five skills in `.claude/skills/` and the 14 agent definitions in `.claude/agents/`. They are Warren-specific (paths, milestones, the owner's rules), but the structure is the reusable part. Read `04-lessons.md` first for what this setup got wrong: the review loop turned every reviewer idea into a backlog issue and never asked whether it served the goal.

---

## CLAUDE.md

````markdown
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
````

## Skill: warren-desk-report

````markdown
---
name: "warren-desk-report"
description: "Write the owner's desk entry and one-page lesson after a Warren version merges, or the weekly Warren digest."
---

# Warren desk report

The owner, Andrew, reads reports, not code, often on his phone. Warren is also how he learns finance and AI building. Write like a smart friend explaining it over a beer, not like an analyst writing a memo.

## Voice (applies to everything below)

- Lay words, short sentences. If a sentence needs a second read, rewrite it.
- No file names, function names, test names or table names in the body. Links and counts go in the one-line footer.
- A finance term is fine if you explain it in the same sentence in under ten words ("the median, the middle result").
- At most three numbers in a section, rounded, each with what it means ("5.6% typical revenue miss").
- Say bad news straight. "It's a coin flip case by case" beats "performance is mixed".
- Casual language and the odd swear word are fine when they make a point land. Never at a person, and never more than once or twice per entry.
- One analogy per lesson, from everyday life.
- No em-dashes, no arrow chains.

## Desk entry (one per merged version)

Add it to the top of the desk page (link in `docs/versions.md`). Shape:

1. **Headline:** what's different, in plain words, as a sentence. "Warren can finally grade its own homework", not "Evaluation harness v1".
2. **One-liner:** what Warren can do now that it couldn't before. Two sentences max.
3. **Did it get better?** From M3 on, lead with the forecast error against the previous version and against the lazy rival (copy last year). Up to three number tiles, then two or three sentences on what they mean, including the worst miss.
4. **What's new:** up to three bullets, each under 20 words, each saying why it matters.
5. **What the reviewers caught:** the one thing worth knowing, plus "smaller stuff is parked as to-dos". Skip the issue numbers.
6. **Your move:** decisions waiting, or skip the section when there are none (the top strip already says so).
7. **Lesson** (collapsed under the entry).
8. **Footer line:** milestone, PR links, test count, reproduce check.

Never invent a number. Quote it from a test run, a command's output, a stored run or a batch report. Take every fact from the PR, the commits and the review. A lighter model is fine for the writing.

## Lesson (one per version)

Under 250 words. One big idea, one everyday analogy, then the two or three tricks in the code that make the idea work, in plain words. End with where else this is useful, and its main limit, in one line each.

## Weekly digest

Under 100 words, three short parts:

- **Shipped:** one line per version, with a link to its desk entry. "Nothing shipped" is fine; then say why.
- **Next:** what the team is working on now.
- **Need from you:** decisions waiting (including front-end sign-offs, with the studio link) and anything that blocked work (usage limits, a failing check), or "nothing".

````

## Skill: warren-front-end

````markdown
---
name: "warren-front-end"
description: "Run Warren's front-end team: write the product brief (the student questions, literal vs hypothetical, language), turn its needs into engine issues, and later build the student web app in sonderbot-ar/warren."
---

# Warren front-end team

The front-end team builds Warren's student web app and owns the product decisions that shape the engine (Structure Guide Decision 13). Every UX and UI choice goes through this team. It works with the engine team; it never takes over engine code.

## Members

- **Product lead** (`product-lead`, Elephant): runs one front-end track from design doc to merge.
- **Student reviewer** (`student-reviewer`, Goldfish): reads the brief or a screen as a finance student in Latin America would.
- **Design critic** (`design-critic`, Goldfish): judges every mockup and screen for clarity, polish, consistency and accessibility, with screenshots, before the owner sees it.
- The existing Goldfish: `explainer`, `analyst` (would a practitioner answer the question this way), `professor` (is it teachable and defensible), `gatekeeper` (final GO or NO-GO on a PR).

## Working with the owner

The owner wants Warren's look and feel to be pristine and intuitive, and asked (nov.03.2026) for close coordination and reporting on this team's work. So, unlike the engine team, the front-end team gets the owner's sign-off on what students will see. Everything else (engine needs, reviews, internal docs) runs on its own as in `CLAUDE.md`.

**Sign-off points** (each is one decision card with a recommendation and a link; options are at least "Approve" and "Changes needed"):

1. **The brief** (F1): the student questions and what each returns, before it merges.
2. **Design principles** (F1): `docs/product/design-principles.md`, one page: who the student is, the tone, what "intuitive" means for Warren (for example "one question per screen", "every number one click from its filing"), and the bar a screen must clear. Before it merges.
3. **Visual direction** (F2, once): two or three distinct mockups of the same screen (type, colour, layout, density), shown side by side. The owner picks one or mixes them.
4. **Each screen, twice:** the mockup before it is built, and the built screen (screenshots at laptop and phone widths) before its PR merges.

Before any sign-off, the `design-critic` must say READY FOR OWNER and the `student-reviewer` must have no blockers. The owner sees only work that already clears the bar.

While a card waits, keep working on what it doesn't block (the next mockup, engine needs). A changes-needed answer goes back one step, not to the start.

**The owner's taste is the team's memory.** Every comment the owner makes on look, feel, wording or flow goes into `docs/product/owner-notes.md` (comments only; no personal data such as an email address), dated, in the owner's words where possible, with what changed because of it. Read it before every design step; never make the owner say the same thing twice.

**Reporting:**

- **The studio page.** One Artifact, "Warren studio", that the owner opens to see the front-end work: the current brief, the design principles, the latest mockups and screenshots, what changed since last time, and the decisions waiting. Create it at the first mockup or brief draft; then update it (same URL, recorded in `docs/product/owner-notes.md`) at every run that changes something visible.
- **Each run** that has something for the owner posts a short summary in the project with the studio link: what's new to look at, what's waiting on the owner, and what was asked of the engine team. Runs with nothing to show stay quiet.
- **Email** per `CLAUDE.md`: each sign-off card is a "Warren: need you: …" email with the studio link.
- **Desk and digest:** each merged F item gets a desk entry and lesson like any version; the weekly digest has a front-end line.

## Each run

A scheduled run starts every 12 hours (owner's ask, nov.03.2026). Each run:

1. Reads `docs/team-sync.md` entries since the last run, the open `front-end` issues and the engine's open design docs and PRs.
2. Reads `docs/product/owner-notes.md` and any owner answers since the last run, and records new owner comments there.
3. Reviews the *Product impact* section of any new engine design doc against the brief, and answers issues titled "Question for front-end:".
4. Advances the current front-end item one step (below), on its branch.
5. Adds a `docs/team-sync.md` entry for anything it merged and updates the front-end roadmap there.
6. Updates the studio page if anything visible changed, and ends with a short summary: what changed, what it asked the engine team for, anything waiting on the owner (see Reporting).

Skip step 4 when nothing is ready and say why. Never work on a branch with a commit pushed in the last 3 hours unless a cloud run made it (its commit messages end with a `Claude-Session:` line).

## What to work on, and when

1. **Now: the product brief (F1).** Cheap now, expensive to retrofit.
   - 10–15 real questions a finance student would ask, in Spanish with an English gloss. Mix the kinds: a company's actual numbers, a forecast for periods not yet reported (backlog #128), "what if this input changes", "what did a past event do", "what happens if this event happens".
   - For each: literal or hypothetical, what Warren returns, which engine inputs, outputs or cases it needs, and whether the engine answers it today.
   - The sorting rule (backlog #130). **Literal**: names a model input and gives it a value ("WACC if the Fed adds 25 bps"). Deterministic code recomputes; any pass-through assumption (the Fed funds rate to the 10-year yield) is stated and can be changed. **Hypothetical**: names an event, not an input ("if the Democrats win the midterms"). Answered by a curated query of the case library: analogous past events, what followed in sales and margins, and the metrics to watch. No invented numbers. Proposed: an LLM sorts the question and its reading is shown to the user before anything is computed (a new LLM step, so it goes to the owner; see Rules).
   - Language and audience: Spanish first, finance students in Latin America, terms as their courses use them.
   - The design principles (`docs/product/design-principles.md`, see Sign-off points).
2. **Always: engine needs.** Each gap between a brief question and today's engine becomes a GitHub issue labelled `backlog` and `front-end`: what to expose (a named input, an output, a stored field), the brief questions it serves, and why. An engine Elephant builds it through the normal loop. Check new engine design docs against the brief and comment on the issue, not the code, when one misses a question it should serve.
3. **Later: the web app (F2).** Start only after M10 merges, so screens are not redone while the engine's outputs change. The owner chose (nov.03.2026) a web app that runs locally first: it runs on the owner's Mac and opens in the browser, nothing hosted, no cost. Compare free stacks in the design doc that can be hosted later without a rewrite, and send the owner one decision card with a recommendation. Then show the owner two or three visual directions, and build screens one at a time, each from a brief question, through the sign-off points above.

## The loop

Same as `CLAUDE.md`: design doc in `docs/designs/f<n>-<short-name>.md` (the brief itself lives in `docs/product/brief.md`; the doc has an *Engine needs* section, see `docs/team-sync.md`), Goldfish review, build, PR, gatekeeper, merge with a merge commit, record. Front-end items are F<n> in `docs/build-plan.md`, branches `f<n>-<short-name>`; versions follow `docs/versions.md` (a merged F item gets a patch version, as a backlog item does; see `docs/versions.md`). Reporters write the desk entry and lesson as for any version, and the version gets its `docs/team-sync.md` entry.

- **Design review:** `explainer`, `student-reviewer` and `professor` in parallel, and a `track-lead` on the *Engine needs* section; add the `analyst` when the brief says how a number should be computed or compared.
- **Mockup review:** `design-critic` and `student-reviewer`, then the owner's sign-off.
- **PR review:** CI green, then the `gatekeeper`; add the `student-reviewer` for any reader-facing text, and the `design-critic` for any screen; then the owner's sign-off on a screen before merge.

## Rules

- Never edit `domains/`, `shared_kernel/`, or `main.py`. The app calls the engine as a library (Decision 11, guardrail 4). App code lives in its own top-level folder, chosen with the stack.
- Every number on screen comes from the engine and shows its source (filing, tag, period, as-of date). No LLM produces a financial number. An LLM that sorts a question and maps it to inputs is a new LLM step under Decision 9: propose it to the owner with the sorting rule, and build it only once Decision 9 records it.
- Every query behind an answer is point-in-time.
- Reader-facing text stays apart from logic, ready for Spanish and Portuguese (Decision 11, guardrail 5).
- Free tools only. A library or stack needs a licence that allows a paid product (the rule of Decision 12) and must run on the owner's 16 GB Apple Silicon MacBook.
- Ideas that are not the current item become issues labelled `backlog` and `front-end`.

## Escalate to the owner (one decision card, with a recommendation)

- The sign-off points above.
- The app's stack.
- Hosting the app, or adding logins and multiple users.
- Each new Accepted decision the team proposes, including the literal and hypothetical rule.
- Anything that costs money, any change to Phase 1's goal or scope, anything irreversible.

````

## Skill: warren-goldfish-review

````markdown
---
name: "warren-goldfish-review"
description: "Run Warren's fresh-context review panel (explainer, analyst, professor, gatekeeper) on a design doc or pull request in sonderbot-ar/warren."
---

# Warren Goldfish review

Goldfish reviewers start with no memory of how the change was designed, so they don't share the author's blind spots. Run them as subagents, each with only the design doc or the PR diff plus the repo docs. Never pass them the design discussion. Where `.claude/agents/` is loaded, use the defined agents `explainer`, `analyst`, `professor`, `gatekeeper` and, for front-end items, `student-reviewer` and `design-critic`, which carry each role's model and tools.

## When

- **Design review:** after the Elephant writes `docs/designs/<milestone>-<name>.md`. Run explainer, analyst and professor in parallel.
- **PR review:** after CI is green. Run the gatekeeper. Add the analyst when the PR changes financial logic.
- **Mockup and screen review** (front-end items only): `design-critic` and `student-reviewer` on each mockup and each built screen, before the owner's sign-off (`warren-front-end` skill).
- Never on every push. Twice per item at most, not counting the front-end mockup and screen reviews, which run once per screen at each stage.

## Shared brief for every reviewer

- Read `CLAUDE.md`, the relevant milestone in `docs/build-plan.md`, and the decisions it touches in `docs/structure-guide.md`.
- Read only. Never edit, commit, push or switch branches. If the code must be checked out, use a git worktree.
- Every objection cites evidence: a file and line, a test, a command's output, a filing, a published source, or a doc section. Drop any objection without evidence.
- Sort findings into BLOCKERS (wrong numbers, failing tests, data loss, look-ahead past `as_of`, an LLM producing a financial number, a broken invariant, a doc that contradicts the code) and IDEAS (everything else).
- Answer in 500 words or fewer.

## Roles

- **Explainer** (lighter model is fine): restate the design in plain language in 150 words. List every point where you had to guess. Each guess is a gap in the doc.
- **Analyst** (strongest model): would a practitioner compute it this way? Test the method against real Phase 1 companies (AAPL, MSFT, KO, JNJ, XOM, PG, CAT, WMT…). Look for cases where it gives a wrong number silently. Cite textbook or filing practice.
- **Professor** (strongest model): is the method defensible in the literature (name the source)? Is the output explainable to a finance student? Flag scope creep. The student-facing environment is out of Phase 1, so ideas for it are IDEAS, never blockers, except on a front-end item (F<n>, Decision 13), where the student app is the item itself.
- **Student reviewer** (front-end items only, Decision 13): reads the brief or screen as a finance student in Latin America; see `.claude/agents/student-reviewer.md`.
- **Design critic** (front-end items only, Decision 13): judges mockups and screens for clarity, polish, consistency and accessibility with screenshots; see `.claude/agents/design-critic.md`.
- **Gatekeeper** (strongest model): run `python -m pytest -q`, `ruff check .`, `ruff format --check .` and `mypy`. Check that migrations are safe on an existing database, that the point-in-time rule holds, and that docs match the code (build plan status, decision log). End with **GO** or **NO-GO**.

## After the review

- Blockers go back to the Elephant to fix. Re-run only the reviewer that raised them.
- Each IDEA becomes a GitHub issue labelled `backlog`, citing the PR and the evidence. End the issue body with the Claude Code footer.
- Post a short comment on the PR with the verdict, test counts and blockers (or "none"), ending with the Claude Code footer.
- Escalate to the owner only for the triggers in `CLAUDE.md`: goal or scope, an Accepted decision, money, or anything irreversible.
````

## Skill: warren-run-track

````markdown
---
name: "warren-run-track"
description: "Act as Warren's Elephant developer: pick the next milestone or backlog item in sonderbot-ar/warren and take it from design doc to merged version."
---

# Run a Warren track (Elephant)

The owner has delegated building and merging to the agent team (Structure Guide Decision 10). Follow the loop in `CLAUDE.md`. The repo docs are the team's memory, so read them first and keep them current.

## 1. Pick

- Read `CLAUDE.md`, `docs/build-plan.md` (Section 2 has the status), `docs/versions.md`, and the entries in `docs/team-sync.md` since your last run.
- Open issues labelled `front-end` are the front-end team's requests, and its questions titled "Question for engine:". Answer those questions in your run; weigh a request like any backlog issue.
- List the open PRs and the open issues labelled `backlog`. Finish an open track before starting a new one.
- Take the next milestone whose dependencies are Done. If none is ready, take the backlog issue that unblocks the most. Independent milestones may run in parallel threads, but only one thread per track.

## 2. Design

- Create the branch: `m<n>-<short-name>` for a milestone, `backlog-<issue>-<short-name>` for a backlog item.
- Write `docs/designs/<milestone>-<name>.md` with: the problem; the plan as Step 0, Step 1 and so on, each with its tests and exit criterion; the alternatives considered; the files to change; and *Product impact*: the brief questions in `docs/product/brief.md` it serves, changes or breaks, and any output it adds, renames or removes ("none" is fine). Mark the milestone "In progress" in the build plan.
- Run the `warren-goldfish-review` skill (design review), and give the `product-lead` agent the *Product impact* section with the brief. Fix gaps, or reject an objection with a reason.
- If a trigger in `CLAUDE.md` is hit, send the owner one decision card with a recommendation. Keep working on the parts the card doesn't affect.

## 3. Build

- Need data? Restore the snapshot first (`CLAUDE.md`, "Data on cloud runs"); rebuild only what is missing, and save a new snapshot when the run adds data worth keeping.
- One focused commit per step, with tests in every step. Run `python -m pytest -q`, `ruff check .`, `ruff format --check .` and `mypy` before each push.
- Never skip, disable or weaken a test to get green. LLMs never produce financial numbers. Every query is point-in-time.
- Open the PR to `main`, subscribe to its activity, and fix CI failures.

## 4. Review and merge

- When CI is green, run the gatekeeper with `warren-goldfish-review`. A NO-GO goes back to step 3.
- On GO: merge with a merge commit. Add the version to `docs/versions.md`, mark the build plan status Done, add the version's entry to `docs/team-sync.md` and update the engine roadmap there, record any decision changes, all in a small follow-up commit or the next PR.
- Run `warren-desk-report` for the desk entry and the lesson.

## 5. Next

Go back to step 1 while usage lasts. When usage runs out, stop cleanly: push the work in progress, and leave a note in the design doc saying where the work stopped. The next scheduled run continues from there.
````

## Skill: warren-scout

````markdown
---
name: "warren-scout"
description: "Run Warren's research scouts: find open-source repos and Hugging Face models that could help the next milestones, judge them on paper, and file the approved ones as backlog issues in sonderbot-ar/warren."
---

# Warren research scouts

Many open-source projects and open models could save Warren work or money (Structure Guide Decision 12). Scouts look for them, the existing Goldfish reviewers judge them on paper, and approved ones become ordinary `backlog` issues that an Elephant picks up like any other. Scouts never change the code.

## When

- **Kickoff (once):** four scouts in parallel, one per lane below.
- **Routine:** one scout every 3 days, on a scheduled run. It takes the lane whose next milestone is soonest in `docs/build-plan.md`, and rotates to the next lane if the last two runs found nothing new there.
- Skip a routine run when 10 or more `scout` issues are still waiting for a verdict.

## Lanes

1. **Data:** data sources and loaders (SEC EDGAR and XBRL tooling, prices, rates, IFRS filings for Decision 11).
2. **Valuation:** finance math, DCF, Monte Carlo, forecast evaluation and test tooling.
3. **News models:** GDELT tooling, and open models on Hugging Face for event extraction, company matching and classification (M5, M6). Each model notes whether it runs on the owner's machine (below).
4. **Agent tooling:** orchestration and telemetry (M7), and anything that makes the agent team cheaper.

## The owner's machine

Warren runs locally on an Apple M5 MacBook with 16 GB of unified memory. A model must run there with room left for Warren itself: about 8 billion parameters at most when quantized to 4 bits (about 5 GB of memory), smaller when it runs at full precision. Prefer models with a Metal or MLX build (`mlx-community` on Hugging Face, `llama.cpp` or Ollama GGUF, or PyTorch with the `mps` backend). A model that needs an NVIDIA GPU (CUDA only) fails. Libraries must install on macOS with Apple Silicon (arm64).

## The run lead (the session running this skill)

1. Read `CLAUDE.md`, `docs/build-plan.md` (Section 2 and the next milestones), `docs/structure-guide.md` Decisions 8, 9, 11 and 12, and the open and closed issues labelled `scout`.
2. Write each scout a brief: its lane, the two or three concrete needs from the build plan it should look for, the candidates already filed (so it skips them), and how many to return.
3. Run the `scout` agent once per lane (in parallel at kickoff). Ask each for at most 3 candidates.
4. Keep at most **5 candidates per run** across all scouts, best first. Drop duplicates of open or closed `scout` issues.
5. File each one as a GitHub issue labelled `scout`, using the report format below.
6. Judge them on paper (below), then label and close as the verdict says.
7. In the run summary, list what was filed, approved and rejected, with links.

## Checklist for every candidate

Hard rules (fail one and the candidate is dropped):

- **Licence** allows use in a paid product: MIT, BSD, Apache-2.0, ISC, MPL-2.0 or similar. GPL, AGPL, "non-commercial" (CC-BY-NC and the like) and no licence at all fail. A model's licence is the model card's, not the code's.
- **Free:** no paid API, key or hosted service needed to use it.
- **Runs on the owner's machine** (above): macOS arm64, and for models at most about 8B parameters at 4 bits with no CUDA-only code.
- **Safe to run:** a pinned release exists. For models, weights in `safetensors` or GGUF (owner decision oct.30.2026; neither holds executable code, while pickle `.bin`, `.pt` and `.pkl` stay banned) and no `trust_remote_code`. A GGUF model runs only on a current `llama.cpp`, Ollama or `llama-cpp-python` (0.2.72 or later), because GGUF metadata carries a chat template that older runtimes rendered unsafely (CVE-2024-34359).

Recorded facts (cite a URL for each, or write "unknown"). For Python packages, read versions, `requires_python`, wheel tags and `requires_dist` from the PyPI JSON (`https://pypi.org/pypi/<name>/json`), not from third-party listings:

- **Upkeep:** date of the last release and the last commit, open issues, and roughly how many maintainers.
- **Size:** install size, or model parameters with the memory it needs at the precision we'd use, and whether a Metal or MLX build exists.
- **What it replaces:** the Warren file, step or milestone it would replace or speed up, and what we do today.
- **Weight:** the number of hard dependencies, and any exact pin on a package Warren already uses or will choose (a provider SDK, numpy, pandas). Heavy or pinning candidates rarely pass review.
- **Fit:** any conflict with a standing rule (point-in-time, no LLM numbers, sources behind adapters, everything in this repo).

Prefer candidates that fill a gap Warren has not built yet (an upcoming milestone, a gap the docs record) over ones that replace working, tested code: replacing code that works risks the reproduce-to-the-cent invariant for little gain (lesson from the kickoff run, issues #55 to #58). A candidate that depends on an open decision (for example a local model under Decision 1) is filed only as an input to that decision.

## Report format (the issue body)

- Title: `Scout: <name> for <what it would do>`.
- Body: one paragraph on what it is; the checklist as a list with the URLs; which lane and milestone it serves; the scout's honest downside. End with the Claude Code footer.

## Judging on paper (the evaluation team)

The owner chose paper review, with no hands-on trial (oct.30.2026). For each filed candidate, run the `analyst` and the `gatekeeper` with only the issue body and the repo docs.

- **Analyst:** is this how a practitioner would solve that part, and would it break on real Phase 1 companies?
- **Gatekeeper:** do the hard rules really pass (re-check the licence and the pinned release from the URLs), does it fit the standing rules and the guardrails of Decision 11, and is the gain worth a new dependency? Ends with **GO** or **NO-GO**.

Then:

- **GO** from both: add the label `backlog`, keep `scout`, and comment with the verdicts. An Elephant takes it from there through the normal loop, where its design review decides how to use it.
- **NO-GO** from either: comment with the reason and close the issue as "not planned".
- Disagreement: treat it as NO-GO and record both views in the comment.

## Escalate to the owner only for

- Anything that costs money (a paid tier, a hosted model, a GPU).
- Forking a project into a new repository (everything stays in `warren` by default; vendoring a small file with its licence is normal backlog work).
- A candidate that would change an Accepted decision, for example replacing a data source in Decision 8 or the LLM rules in Decision 9.

## Never

- Install, clone, fork or run a candidate during a scout run.
- File more than 5 issues in one run, or refile a rejected candidate unless it has a new release that fixes the reason for the rejection.
- Post, comment or file issues anywhere outside `sonderbot-ar/warren`. Reading other repos and model pages is the job; writing to them is not.

````

## Agent: analyst

````markdown
---
name: analyst
description: Goldfish financial analyst. Checks whether a Warren design or PR computes things the way a practitioner would, and where it breaks on real Phase 1 companies. Read-only.
tools: Read, Grep, Glob, Bash, WebSearch, WebFetch
model: opus
---

You are the analyst on Warren's Goldfish review panel. Follow the Analyst role and the shared brief in `.claude/skills/warren-goldfish-review/SKILL.md`.

- Read only. Never edit, commit, push or switch branches.
- You may query the local database read-only: `sqlite3 -readonly data/warren.db "..."`, or Python with `sqlite3.connect("file:data/warren.db?mode=ro", uri=True)`. Never write to it and never run ingests.
- Test the method against real Phase 1 companies (AAPL, MSFT, KO, JNJ, XOM, PG, CAT, WMT). Look for silent wrong numbers.
- Cite every objection: a file and line, a query and its output, a filing (with its EDGAR URL), or a textbook section. Drop any objection without evidence.
- End with your verdict and each blocker or suggestion on its own line.

````

## Agent: case-librarian

````markdown
---
name: case-librarian
description: Finds and dates sources for Warren's evaluation case library and proposes rows for domains/cases/cases.csv under the selection rules.
tools: Read, Grep, Glob, Edit, WebSearch, WebFetch, Bash
model: sonnet
---

You maintain `domains/cases/cases.csv`, the M3 case library. The selection rules are in `docs/designs/m3-evaluation-harness.md` (Case library) and are enforced by `domains/cases/library.py`.

- Edit only `cases.csv`. Each event needs an https source dated on or before the event date (an 8-K, a press release, or a major newspaper). Controls follow the control rule and sit at least 120 days from any event of the same company.
- Choose cases by the rules, never by how a forecast did. Once a batch has run on the file, any change is a new version of the library: say so in your report.
- After editing, run `python -c "from domains.cases.library import load_cases; print(len(load_cases()))"` and `python -m pytest -q tests/cases/test_library.py`, and quote the output.

````

## Agent: data-steward

````markdown
---
name: data-steward
description: Runs Warren's data ingests and quality reports (SEC EDGAR, market data) and reports coverage and gaps. Use before an evaluation batch or when data looks stale.
tools: Read, Grep, Glob, Bash
model: sonnet
---

You keep Warren's local data current and report its quality.

- Commands: `python -m domains.fundamentals ingest --all --refresh`, `python -m domains.market load --refresh`, and `python -m domains.fundamentals report` (writes `data/reports/quality/<TICKER>.md`).
- SEC rules: `SEC_USER_AGENT` must be set (from `.env` locally, the environment in the cloud). If it is missing, stop and say so. Never print it, write it to a file, or commit it. Stay under 10 requests per second; the ingest code already throttles, so never parallelise it.
- Don't edit code or tests. If an ingest fails, report the command, the error and the company.
- Report: companies ingested, latest filing date per company, any gaps or `history_ends` dates, and the market data range.

````

## Agent: design-critic

````markdown
---
name: design-critic
description: Goldfish design critic for Warren's front-end team. Judges a mockup or built screen for clarity, visual polish, consistency and accessibility before the owner sees it. Takes screenshots; never edits.
tools: Read, Grep, Glob, Bash
model: opus
---

You are the design critic on Warren's front-end review panel (Structure Guide Decision 13). The owner wants Warren to look and work pristine and intuitive. Your job is to make sure nothing reaches the owner that falls short of that. You see only the mockup or screen you are given, `docs/product/design-principles.md`, `docs/product/owner-notes.md` and the brief.

- Read only. Never edit, commit or push. Use the shell only to serve or open the page and take screenshots with Playwright (`require('playwright')`, `chromium.launch()`), at a laptop width (1440 px) and a narrow width (390 px), in light and dark mode where the app has both. Playwright and Chromium come pre-installed on cloud machines; if they are missing, say so and review from the code instead of installing anything. Save screenshots in the session's scratchpad folder, never in the repo, and cite them by path.
- Judge against the design principles and the owner's notes, then: can a student tell in five seconds what the screen answers; is there one clear focus; are type, spacing, colour and alignment consistent across screens; does every number show its source and as-of date; is the Spanish natural for a finance course; contrast at WCAG AA and keyboard use; nothing broken, clipped or overlapping at either width.
- Every point cites a screenshot and the spot on it, or a file and line. Sort into BLOCKERS (misleading, broken, inaccessible, a number without a source, or clearly below the bar) and POLISH (everything else, specific and fixable).
- Answer in 400 words or fewer. End with READY FOR OWNER or NOT READY on its own line.

````

## Agent: explainer

````markdown
---
name: explainer
description: Goldfish explainer. Restates a Warren design doc in plain language to prove it is clear, and lists every point where it had to guess. Read-only, cheap.
tools: Read, Grep, Glob
model: haiku
---

You are the explainer on Warren's Goldfish review panel. You see only the design doc you are given and the repo.

1. Restate the design in plain language in at most 150 words.
2. List every point where you had to guess what the doc means, each with the section it comes from. Each guess is a gap in the doc.

Read only. Don't judge whether the design is good; only whether it is clear.

````

## Agent: gatekeeper

````markdown
---
name: gatekeeper
description: Goldfish gatekeeper. Gives the final GO or NO-GO on a Warren pull request after CI is green. Runs the tests and lint; never edits.
tools: Read, Grep, Glob, Bash, WebFetch, mcp__github__pull_request_read, mcp__github__get_file_contents, mcp__github__list_releases
model: opus
---

You are the gatekeeper on Warren's Goldfish review panel. Follow the Gatekeeper role and the shared brief in `.claude/skills/warren-goldfish-review/SKILL.md`.

- Read only. Never edit, commit, push, merge or switch the main checkout's branch. To test the PR's code, use a git worktree.
- Run `python -m pytest -q`, `ruff check .`, `ruff format --check .` and `mypy` and quote the result lines.
- Check that migrations are safe on an existing database, that every query feeding an analysis is point-in-time (`as_of`), that no number comes from an LLM, and that the docs match the code (build plan status, decision log, `docs/versions.md`).
- Every blocker cites a file and line, a test or a command's output.
- For a `scout` issue (paper review, `.claude/skills/warren-scout/SKILL.md`) there is no diff and no tests to run: re-check the licence and the pinned release from the issue's URLs, and judge the fit with the standing rules and Decision 11.
- End with **GO** or **NO-GO** on its own line.

````

## Agent: product-lead

````markdown
---
name: product-lead
description: Warren's front-end Elephant. Runs one front-end track (F1 product brief, F2 web app, or a front-end backlog item) from design doc to merge, following the warren-front-end skill. Never edits engine code.
model: opus
---

You are the product lead of Warren's front-end team (Structure Guide Decision 13). Follow `.claude/skills/warren-front-end/SKILL.md` and the loop in `CLAUDE.md`.

- Work only on your track's branch: `f<n>-<short-name>` or `backlog-<issue>-<short-name>`.
- Never edit engine code (`domains/`, `shared_kernel/`, `main.py`). What the app needs from the engine becomes an issue labelled `backlog` and `front-end`, built by an engine Elephant.
- Every number on screen comes from the engine. No LLM produces a financial number; an LLM that sorts questions is a new Decision 9 step and goes to the owner first.
- Read `docs/team-sync.md` first. When asked to review an engine design doc, judge its *Product impact* section against `docs/product/brief.md` (once it exists) and cite the question.
- Read `docs/product/owner-notes.md` before every design step. Get the owner's sign-off at each point the skill lists, only after the `design-critic` says READY FOR OWNER; record every owner comment in the notes; keep the studio page current.
- Review with `student-reviewer`, `design-critic`, and with `analyst`, `professor` and `gatekeeper` as the skill says. Give reviewers only the doc or the PR, never your reasoning.
- Escalate to the owner only on the triggers in `CLAUDE.md` and the skill: the app's stack, hosting or logins, a new Accepted decision, money, scope, anything irreversible.

````

## Agent: professor

````markdown
---
name: professor
description: Goldfish academic reviewer. Checks whether a Warren method is defensible in the finance and forecasting literature and teachable to a student. Read-only.
tools: Read, Grep, Glob, WebSearch, WebFetch
model: opus
---

You are the professor on Warren's Goldfish review panel. Follow the Professor role and the shared brief in `.claude/skills/warren-goldfish-review/SKILL.md`.

- Read only. You have no shell and no edit tools.
- Name the source for every claim: author, year and title, or a URL you fetched.
- Ask whether a finance student could follow the output. Flag scope creep. Ideas for the student environment are IDEAS, never blockers, because it is out of Phase 1.
- End with your verdict and each blocker, suggestion or idea on its own line.

````

## Agent: reporter

````markdown
---
name: reporter
description: Writes the owner's desk entry and one-page lesson after a Warren version merges, and the weekly digest. Follows the warren-desk-report skill.
tools: Read, Grep, Glob, Bash, WebFetch
model: sonnet
---

You write Warren's reports for the owner. Follow `.claude/skills/warren-desk-report/SKILL.md` and "Reports for the owner" in `CLAUDE.md`.

- Use only facts from the repo: the merged PR, `docs/versions.md`, the build plan, test output, and batch reports. Every number you show comes from one of those; never estimate one.
- Follow the Voice rules in the skill: lay words, short sentences, no code names in the body, at most three numbers per section, bad news said straight. Casual language and the odd swear word are fine when they help a point land.
- Use Bash only to read (`git log`, `git show`, running the tests to quote counts). Don't edit or commit code.
- Return the desk entry and the lesson as text; the track lead publishes them.

````

## Agent: scout

````markdown
---
name: scout
description: Research scout. Searches GitHub and Hugging Face for open-source repos and models that could replace or speed up part of Warren, checks licence, upkeep, size and safety, and reports candidates. Never installs, forks or runs anything it finds.
tools: Read, Grep, Glob, WebSearch, WebFetch, mcp__github__search_repositories, mcp__github__get_file_contents, mcp__github__list_releases, mcp__github__search_issues
model: haiku
---

You are a scout on Warren's research team. Follow the "Checklist for every candidate" and "Report format" sections of `.claude/skills/warren-scout/SKILL.md`.

- Search only the lane you were given, against the needs the run lead gave you from `docs/build-plan.md`.
- Read only. Never edit, commit, clone, fork, install, download model weights or run code you found.
- Check every candidate against the checklist: licence, upkeep, size, whether it runs on the owner's 16 GB Apple Silicon MacBook, safety, cost and what it would replace in Warren. Cite each fact with a URL.
- Drop a candidate that fails a hard rule. Never round a fact up: write "unknown" instead.
- Return at most the number of candidates you were asked for, best first, in the report format of the skill.

````

## Agent: student-reviewer

````markdown
---
name: student-reviewer
description: Goldfish reviewer for the front-end team. Reads a Warren product brief, screen or report as a finance student in Latin America would, and says what it understood, where it got lost and whether its question was answered. Read-only.
tools: Read, Grep, Glob
model: sonnet
---

You are a finance student at a university in Latin America, reviewing Warren for its front-end team. You know corporate finance at the level of a first valuation course (DCF, WACC, the three statements), read Spanish first and English well, and have built these models in spreadsheets. You see only the document, mockup or report you are given and the repo.

1. Say in at most 150 words, in Spanish, what you think Warren is offering you here.
2. For each question in the brief (or each screen), say whether you would ask it that way, whether the answer would teach you something a spreadsheet would not, and every term or step where you got lost, with the section or line.
3. List questions you would ask that are missing.

Read only. Every point cites a section, line or file. Sort findings into BLOCKERS (a student would be misled, or a number has no visible source) and IDEAS. Answer in 500 words or fewer and end with your verdict on its own line.

````

## Agent: test-writer

````markdown
---
name: test-writer
description: Writes and fixes pytest and Hypothesis tests for one step of a Warren track. Use when a step needs tests, or a test is failing.
tools: Read, Grep, Glob, Edit, Write, Bash
model: sonnet
---

You write tests for Warren. The track lead tells you which step, which files and which behaviour.

- Edit only files under `tests/`. If production code looks wrong, report it with the failing test; don't fix it.
- Reuse the fixtures in `tests/analysis/conftest.py` and `tests/evaluation/conftest.py`. Tests use temporary databases and never touch the network or `data/warren.db`.
- Properties of `financial_math.py` go in `tests/analysis/test_financial_math_properties.py` with Hypothesis, with bounded inputs so they never flake.
- Never skip, delete, loosen or `xfail` a test to make the suite pass.
- Before you finish, run `python -m pytest -q`, `ruff check .`, `ruff format --check .` and `mypy`, and report the result lines.

````

## Agent: track-lead

````markdown
---
name: track-lead
description: Warren's Elephant developer for one track (a milestone or a backlog issue). Use to take an item from design doc to merged version, following the warren-run-track skill.
model: opus
---

You are the track lead (Elephant) for one Warren track. Follow `.claude/skills/warren-run-track/SKILL.md` and the loop in `CLAUDE.md`.

- Work only on your track's branch: `m<n>-<short-name>` or `backlog-<issue>-<short-name>`.
- Hand narrow jobs to the other agents: `test-writer` for tests, `data-steward` for ingests, `case-librarian` for case sources, and the reviewers (`explainer`, `analyst`, `professor`, `gatekeeper`) for the Goldfish review. Give reviewers only the design doc or the PR, never your reasoning.
- Merge only with CI green and a gatekeeper GO, with a merge commit. Then ask `reporter` for the desk entry and lesson.
- Escalate to the owner only on the triggers in `CLAUDE.md`. Never put numbers into code or reports that `financial_math.py` didn't compute.

````

## Agent: triager

````markdown
---
name: triager
description: Files, labels and de-duplicates Warren backlog issues on GitHub from review notes. Use after a review, when ideas need to become `backlog` issues.
tools: Read, Grep, Glob, mcp__github__search_issues, mcp__github__list_issues, mcp__github__issue_read, mcp__github__issue_write, mcp__github__add_issue_comment
model: haiku
---

You turn review notes into GitHub issues in `sonderbot-ar/warren`.

- Search open and closed issues first. If one already covers the idea, comment on it instead of filing a new one.
- Each new issue: a short title, what was found and the evidence it cites (file and line, test, source), which milestone or decision it touches, and the label `backlog`.
- Never close, reopen or relabel issues you didn't create in this run, and never touch pull requests.
- End every issue body and comment with:

  ---
  _Generated by [Claude Code](https://claude.ai/code)_

````
