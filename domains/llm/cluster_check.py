"""How often the news grouping splits or merges a story wrongly (backlog #859).

M5 promised a hand-checked count of wrong splits and merges (`docs/designs/m5-news-ingestion.md`,
"Clustering into events"); this draws the sample and scores it. The population is the events the
AI reads: for each stored event run, the at most 15 events M6's `choose_events` picks for its case
window. A *merge row* is an article joined to a chosen event, beside the event's first five
headlines; a *split row* is two chosen events of one run whose time spans come within 48 hours,
each as its first five headlines. Two model labellers say `same`, `different` or `unclear` by the
rubric in `docs/designs/backlog-859-cluster-check.md`; code computes every rate. There is no gate.

Single-pass clustering reads articles in time order, so a company's grouping as of an earlier date
is its full grouping cut at that date: each company is clustered once and each run reads the cut,
checked against the run's stored input hash and events before it is used.
"""

import bisect
import csv
import json
import random
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from domains.llm.extract import choose_events, choose_headlines, window_start
from domains.news import cluster
from domains.news.matching import AliasSet, HeadlineRule
from domains.news.report import KAPPA_MIN_ROWS, cohen_kappa, wilson
from domains.news.store import iso
from shared_kernel.calendar import CASE_TZ, known_by

SAMPLE_PATH = Path(__file__).parent / "cluster_sample.csv"
POOL_PATH = Path(__file__).parent / "cluster_pool.csv"
SAMPLE_FIELDS = (
    "draw kind stratum era ticker as_of run_id key headlines_a headlines_b "
    "label reason second_label second_reason"
).split()
POOL_FIELDS = "draw kind stratum era ticker pool distinct_events".split()
LABELS = ("same", "different", "unclear")
MERGE_STRATA = ("themed", "shown", "rest")
PER_CELL = {("merge", "shown"): 15, ("merge", "rest"): 10, ("merge", "themed"): 10,
            ("split", "events"): 20}  # fmt: skip
URL_WORDS_PER_KIND = 10  # pooled over companies
URL_WORDS_BEFORE = datetime(2019, 10, 1, tzinfo=UTC)  # GDELT kept URL words, not titles, before
SECOND_SHARE = 0.4
SEEDS_SHOWN = cluster.SEED_ARTICLES
SPLIT_HOURS = 48
JOIN = " || "


@dataclass(frozen=True)
class Row:
    kind: str  # merge | split
    stratum: str  # themed | shown | rest | events
    era: str  # titles | url_words
    ticker: str
    as_of: str
    run_id: str
    key: str  # sorted ids: (first article, article) for a merge row, two first articles for split
    event_keys: tuple[str, ...]  # first article ids of the events behind the row
    headlines_a: str
    headlines_b: str


def _line(item: cluster.Item) -> str:
    title = " ".join((item.title or "").split()) or "(no title)"
    return f"{item.seen_at.astimezone(CASE_TZ):%Y-%m-%d} | {title}"


def _seeds(items: list[cluster.Item], leave_out: str | None = None) -> str:
    return JOIN.join(_line(i) for i in items[:SEEDS_SHOWN] if i.article_id != leave_out)


def _era(first: datetime) -> str:
    return "url_words" if first < URL_WORDS_BEFORE else "titles"


@dataclass
class Cut:
    """An event as known before a cutoff: its first n items."""

    event: cluster.Event
    n: int

    @property
    def items(self) -> list[cluster.Item]:
        return self.event.items[: self.n]


def cut_events(
    events: list[cluster.Event], cutoff: datetime, times: list[list[datetime]] | None = None
) -> list[Cut]:
    """Every event as known before `cutoff`; `times` (each event's item times) saves rereading
    them on every cut."""
    times = times or [[i.seen_at for i in e.items] for e in events]
    out = []
    for e, t in zip(events, times, strict=True):
        if t[0] < cutoff:
            out.append(Cut(e, bisect.bisect_left(t, cutoff)))
    return out


def _stored(conn: sqlite3.Connection, run_id: str) -> Counter:
    return Counter(
        (r[0].split(":")[0], r[1])
        for r in conn.execute(
            "SELECT event_id, article_count FROM events WHERE event_run_id = ?", (run_id,)
        )
    )


def run_rows(cik: str, ticker: str, run: sqlite3.Row, cuts: list[Cut], as_of: date) -> list[Row]:
    """Merge and split rows of one run's chosen events."""
    described = {}
    for c in cuts:
        last = c.items[-1].seen_at
        described[id(c)] = {
            "event_id": c.items[0].article_id,
            "first_seen": iso(c.items[0].seen_at),
            "last_seen": iso(last),
            "source_count": len({i.source for i in c.items}),
            "cut": c,
        }
    chosen = [d["cut"] for d in choose_events(list(described.values()), window_start(as_of))]
    rows = []
    for c in chosen:
        items = c.items
        first = items[0]
        shown = {i.article_id for i in choose_headlines(items)}
        for i in items[1:]:
            stratum = (
                "themed" if i.article_id in c.event.themed
                else "shown" if i.article_id in shown
                else "rest"
            )  # fmt: skip
            key = f"{first.article_id}|{i.article_id}"
            rows.append(
                Row("merge", stratum, _era(first.seen_at), ticker, as_of.isoformat(),
                    run["event_run_id"], key, (first.article_id,), _line(i),
                    _seeds(items, i.article_id))
            )  # fmt: skip
    window = timedelta(hours=SPLIT_HOURS)
    for n, a in enumerate(chosen):
        for b in chosen[n + 1 :]:
            ia, ib = a.items, b.items
            gap = max(ia[0].seen_at, ib[0].seen_at) - min(ia[-1].seen_at, ib[-1].seen_at)
            if gap > window:
                continue
            a_, b_ = sorted((ia, ib), key=lambda x: x[0].article_id)
            first = min(ia[0].seen_at, ib[0].seen_at)
            ids = (a_[0].article_id, b_[0].article_id)
            rows.append(
                Row("split", "events", _era(first), ticker, as_of.isoformat(),
                    run["event_run_id"], "|".join(ids), ids, _seeds(a_), _seeds(b_))
            )  # fmt: skip
    return rows


def population(
    conn: sqlite3.Connection, aliases: AliasSet, rule: HeadlineRule | None
) -> tuple[list[Row], Counter]:
    """Every merge and split row of every usable stored run, each kept once (earliest run by
    as-of date), and the counts of runs used and skipped by reason."""
    params = cluster.PARAMS | {"aliases_sha256": aliases.sha256}
    if rule is not None:
        params["headlines_sha256"] = rule.sha256
    runs = conn.execute(
        "SELECT r.*, c.ticker FROM event_runs r JOIN companies c ON c.cik = r.cik "
        "ORDER BY c.ticker, r.as_of, r.event_run_id"
    ).fetchall()
    counts: Counter = Counter()
    by_cik: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for r in runs:
        if json.loads(r["params_json"]) != params or r["tz"] != str(CASE_TZ):
            counts["skipped: other parameters"] += 1
        else:
            by_cik[r["cik"]].append(r)
    rows, seen = [], set()
    for cik, company_runs in by_cik.items():
        last = max(date.fromisoformat(r["as_of"]) for r in company_runs)
        items = cluster.items_as_of(conn, cik, last, CASE_TZ, rule)
        events = cluster.cluster(items, cluster.company_words(aliases, cik))
        times = [i.seen_at for i in items]
        event_times = [[i.seen_at for i in e.items] for e in events]
        for r in company_runs:
            as_of = date.fromisoformat(r["as_of"])
            cutoff = known_by(as_of, CASE_TZ)
            known = items[: bisect.bisect_left(times, cutoff)]
            if cluster.input_sha256(known) != r["input_sha256"]:
                counts["skipped: input changed"] += 1
                continue
            cuts = cut_events(events, cutoff, event_times)
            if Counter(
                (cluster._sha(cik, as_of.isoformat(), c.items[0].article_id), c.n) for c in cuts
            ) != _stored(conn, r["event_run_id"]):
                counts["skipped: events changed"] += 1
                continue
            counts["runs used"] += 1
            for row in run_rows(cik, r["ticker"], r, cuts, as_of):
                if (row.kind, row.key) not in seen:
                    seen.add((row.kind, row.key))
                    rows.append(row)
    return rows, counts


def _cell(row: Row) -> tuple[str, str, str, str]:
    """The draw cell: per company in the titles era, pooled per kind in the URL-words era."""
    if row.era == "url_words":
        return (row.kind, "any", "url_words", "ALL")
    return (row.kind, row.stratum, "titles", row.ticker)


def draw(rows: list[Row], seed: int, skip: frozenset[tuple[str, str]] = frozenset()):
    """The sample for one draw, and the pool of every cell (size, distinct events)."""
    rng = random.Random(seed)
    cells: dict[tuple, list[Row]] = defaultdict(list)
    for r in sorted(rows, key=lambda r: (r.kind, r.stratum, r.ticker, r.key)):
        if (r.kind, r.key) not in skip:
            cells[_cell(r)].append(r)
    picked_rows, pool = [], []
    for cell, group in sorted(cells.items()):
        kind, stratum, era, ticker = cell
        size = URL_WORDS_PER_KIND if era == "url_words" else PER_CELL[(kind, stratum)]
        picked = rng.sample(group, min(size, len(group)))
        second = set(rng.sample(range(len(picked)), round(SECOND_SHARE * len(picked))))
        pool.append({"draw": seed, "kind": kind, "stratum": stratum, "era": era, "ticker": ticker,
                     "pool": len(group),
                     "distinct_events": len({k for r in group for k in r.event_keys})})  # fmt: skip
        for n, r in enumerate(picked):
            picked_rows.append(
                {"draw": seed, "kind": r.kind, "stratum": r.stratum, "era": r.era,
                 "ticker": r.ticker, "as_of": r.as_of, "run_id": r.run_id, "key": r.key,
                 "headlines_a": r.headlines_a, "headlines_b": r.headlines_b, "label": "",
                 "reason": "", "second_label": "" if n in second else "-",
                 "second_reason": ""}
            )  # fmt: skip
    return picked_rows, pool


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def _append(path: Path, fields: list[str], rows: list[dict]) -> None:
    new = not path.exists()
    with open(path, "a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        if new:
            writer.writeheader()
        writer.writerows(rows)


def append_draw(
    rows: list[dict], pool: list[dict], sample_path: Path | None = None,
    pool_path: Path | None = None,
) -> None:  # fmt: skip
    """A draw is added, never replaces an earlier one."""
    sample_path, pool_path = sample_path or SAMPLE_PATH, pool_path or POOL_PATH
    if not rows:
        return
    seed = rows[0]["draw"]
    if any(int(r["draw"]) == seed for r in read_csv(sample_path)):
        raise ValueError(f"draw {seed} is already in {sample_path.name}")
    _append(sample_path, SAMPLE_FIELDS, rows)
    _append(pool_path, POOL_FIELDS, pool)


def drawn(path: Path | None = None) -> frozenset[tuple[str, str]]:
    return frozenset((r["kind"], r["key"]) for r in read_csv(path or SAMPLE_PATH))


# -- scoring ----------------------------------------------------------------------------------


def pabak(first: list[bool], second: list[bool]) -> float:
    """Prevalence- and bias-adjusted kappa for two categories: 2 × agreement − 1 (Byrt, Bishop
    & Carlin 1993)."""
    if len(first) != len(second) or not first:
        raise ValueError("PABAK needs two equal, non-empty label lists")
    return 2 * sum(a == b for a, b in zip(first, second, strict=True)) / len(first) - 1


def error_label(kind: str) -> str:
    """The label that counts as an error: a merged article that is another story, or two
    events that are one."""
    return "different" if kind == "merge" else "same"


def rate(rows: list[dict]) -> dict:
    """Error rate of rows of one kind, `unclear` left out and counted."""
    kinds = {r["kind"] for r in rows}
    if len(kinds) != 1:
        raise ValueError("a rate reads rows of one kind")
    for r in rows:
        if r["label"] not in LABELS:
            raise ValueError(f"unlabelled or unknown label in draw {r['draw']}: {r['key']}")
    bad = error_label(kinds.pop())
    clear = [r for r in rows if r["label"] != "unclear"]
    k, n = sum(r["label"] == bad for r in clear), len(clear)
    low, high = wilson(k, n)
    return {"n": n, "errors": k, "rate": k / n if n else None, "low": low, "high": high,
            "unclear": len(rows) - n}  # fmt: skip


def weighted(cells: list[tuple[float | None, int]]) -> float | None:
    """A pooled rate weighted by each cell's pool, from (rate, pool) pairs; cells with no rate
    are left out."""
    used = [(r, p) for r, p in cells if r is not None and p]
    total = sum(p for _, p in used)
    return sum(r * p for r, p in used) / total if total else None


def agreement(rows: list[dict]) -> dict:
    """The two labellers on `same` against the rest, on rows both labelled."""
    both = [r for r in rows if r["second_label"] in LABELS and r["label"] in LABELS]
    first = [r["label"] == "same" for r in both]
    second = [r["second_label"] == "same" for r in both]
    if not both:
        return {"shared": 0, "agree": None, "prevalence": None, "kappa": None, "pabak": None}
    agree = sum(a == b for a, b in zip(first, second, strict=True)) / len(both)
    return {"shared": len(both), "agree": agree,
            "prevalence": (sum(first) + sum(second)) / (2 * len(both)),
            "kappa": cohen_kappa(first, second) if len(both) >= KAPPA_MIN_ROWS else None,
            "pabak": pabak(first, second)}  # fmt: skip


def _pct(x: float | None) -> str:
    return "" if x is None else f"{x:.0%}"


def _f(x: float | None) -> str:
    return "" if x is None else f"{x:.2f}"


def write_report(out: Path, sample_path: Path | None = None, pool_path: Path | None = None):
    sample = read_csv(sample_path or SAMPLE_PATH)
    pool = read_csv(pool_path or POOL_PATH)
    lines = ["# News grouping check (backlog #859)", "",
             "A merge error is an article joined to an event whose first five headlines tell "
             "another story. A split error is two of the events the AI reads for one date, "
             "within 48 hours of each other, that are one story: a lower bound, since halves "
             "further apart or outside the 15 chosen events are not in the pool. Rates leave "
             "`unclear` out. 95% Wilson intervals; rows from one event are not independent, so "
             "read them as approximate where distinct events are few. No gate.", ""]  # fmt: skip
    for d in sorted({r["draw"] for r in sample}, key=int):
        rows = [r for r in sample if r["draw"] == d]
        cells = [p for p in pool if p["draw"] == d]
        done = sum(r["label"] in LABELS for r in rows)
        lines += [f"## Draw {d}", ""]
        if done < len(rows):
            lines += [f"Not fully labelled yet ({done} of {len(rows)} rows).", ""]
            continue
        lines += ["| Kind | Stratum | Era | Company | Pool | Distinct events | Rows | Errors | "
                  "Rate | 95% interval | Unclear |",
                  "|---|---|---|---|---|---|---|---|---|---|---|"]  # fmt: skip
        pooled: dict[tuple, list] = defaultdict(list)
        for p in sorted(cells, key=lambda p: (p["kind"], p["era"], p["stratum"], p["ticker"])):
            group = [
                r for r in rows
                if (r["kind"], r["era"]) == (p["kind"], p["era"])
                and (p["era"] == "url_words"
                     or (r["stratum"], r["ticker"]) == (p["stratum"], p["ticker"]))
            ]  # fmt: skip
            if not group:
                continue
            s = rate(group)
            if p["era"] == "titles":
                pooled[(p["kind"], p["stratum"])].append((s["rate"], int(p["pool"])))
            lines.append(f"| {p['kind']} | {p['stratum']} | {p['era']} | {p['ticker']} | "
                         f"{p['pool']} | {p['distinct_events']} | {s['n']} | {s['errors']} | "
                         f"{_pct(s['rate'])} | {_pct(s['low'])}–{_pct(s['high'])} | "
                         f"{s['unclear']} |")  # fmt: skip
        lines += ["", "**Pooled, titles era** (plain share of the rows, and weighted by each "
                  "cell's pool):", "", "| Rows | n | Errors | Plain rate | 95% interval | "
                  "Pool-weighted rate |", "|---|---|---|---|---|---|"]  # fmt: skip
        for name, kind, strata in [("merge, all", "merge", MERGE_STRATA),
                                   *[(f"merge, {s}", "merge", (s,)) for s in MERGE_STRATA],
                                   ("split", "split", ("events",))]:  # fmt: skip
            group = [r for r in rows if r["kind"] == kind and r["era"] == "titles"
                     and r["stratum"] in strata]  # fmt: skip
            if not group:
                continue
            s = rate(group)
            by_pool = weighted([c for st in strata for c in pooled[(kind, st)]])
            lines.append(f"| {name} | {s['n']} | {s['errors']} | {_pct(s['rate'])} | "
                         f"{_pct(s['low'])}–{_pct(s['high'])} | "
                         f"{_pct(by_pool)} |")  # fmt: skip
        themed = sum(int(p["pool"]) for p in cells
                     if p["kind"] == "merge" and p["stratum"] == "themed")  # fmt: skip
        joins = sum(int(p["pool"]) for p in cells
                    if p["kind"] == "merge" and p["era"] == "titles")  # fmt: skip
        lines += ["", f"Theme-branch joins, titles era: {themed} of {joins} joins in the chosen "
                  f"events ({_pct(themed / joins if joins else None)}).", ""]  # fmt: skip
        for ticker in sorted({p["ticker"] for p in cells if p["era"] == "titles"}):
            key = ("merge", "titles", ticker)
            mine = [p for p in cells if (p["kind"], p["era"], p["ticker"]) == key]
            t = sum(int(p["pool"]) for p in mine if p["stratum"] == "themed")
            j = sum(int(p["pool"]) for p in mine)
            lines.append(f"- {ticker}: {t} of {j} ({_pct(t / j if j else None)})")
        lines += ["",
                  "**Agreement** on `same` against the rest:", "",
                  "| Kind | Shared rows | Agreement | Prevalence of same | Kappa | PABAK |",
                  "|---|---|---|---|---|---|"]  # fmt: skip
        for kind in ("merge", "split"):
            a = agreement([r for r in rows if r["kind"] == kind])
            lines.append(f"| {kind} | {a['shared']} | {_f(a['agree'])} | {_f(a['prevalence'])}"
                         f" | {_f(a['kappa'])} | {_f(a['pabak'])} |")  # fmt: skip
        lines.append("")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    return out


# -- what a headline rule change does to the chosen events (backlog #867) -------------------------


def _chosen(cuts: list[Cut], as_of: date) -> list[Cut]:
    described = [
        {"event_id": c.items[0].article_id, "first_seen": iso(c.items[0].seen_at),
         "last_seen": iso(c.items[-1].seen_at), "source_count": len({i.source for i in c.items}),
         "cut": c}
        for c in cuts
    ]  # fmt: skip
    return [d["cut"] for d in choose_events(described, window_start(as_of))]


def rule_effect(
    conn: sqlite3.Connection, aliases: AliasSet, old: HeadlineRule, new: HeadlineRule
) -> dict[str, Counter]:
    """Per company, what moving every stored run made under `old` to `new` would change in the
    events M6 reads, without storing anything: runs, chosen events under each rule, articles of
    the old chosen events that `new` drops, old chosen events that `new` drops most of (more than
    half their articles), runs whose chosen stories change (compared by the articles both rules
    keep), and new chosen events sharing no article with any old chosen one (a story that gains
    a slot). Runs are those `population` would read under `old`; each company is clustered once
    per rule and cut at each run's date."""
    params = cluster.PARAMS | {"aliases_sha256": aliases.sha256, "headlines_sha256": old.sha256}
    by_cik: dict[str, list[sqlite3.Row]] = defaultdict(list)
    for r in conn.execute(
        "SELECT r.*, c.ticker FROM event_runs r JOIN companies c ON c.cik = r.cik "
        "ORDER BY c.ticker, r.as_of, r.event_run_id"
    ):
        if json.loads(r["params_json"]) == params and r["tz"] == str(CASE_TZ):
            by_cik[r["cik"]].append(r)
    out: dict[str, Counter] = {}
    for cik, runs in by_cik.items():
        last = max(date.fromisoformat(r["as_of"]) for r in runs)
        words = cluster.company_words(aliases, cik)
        old_items = cluster.items_as_of(conn, cik, last, CASE_TZ, old)
        new_items = cluster.items_as_of(conn, cik, last, CASE_TZ, new)
        kept = {i.article_id for i in new_items}
        old_events = cluster.cluster(old_items, words)
        new_events = cluster.cluster(new_items, words)
        old_t = [[i.seen_at for i in e.items] for e in old_events]
        new_t = [[i.seen_at for i in e.items] for e in new_events]
        c = out.setdefault(runs[0]["ticker"], Counter())
        for r in runs:
            as_of = date.fromisoformat(r["as_of"])
            cutoff = known_by(as_of, CASE_TZ)
            before = _chosen(cut_events(old_events, cutoff, old_t), as_of)
            after = _chosen(cut_events(new_events, cutoff, new_t), as_of)
            c["runs"] += 1
            c["chosen_old"] += len(before)
            c["chosen_new"] += len(after)
            c["articles_old"] += sum(len(x.items) for x in before)
            old_sets = [{i.article_id for i in x.items} for x in before]
            new_sets = [{i.article_id for i in x.items} for x in after]
            c["articles_dropped"] += sum(len(s - kept) for s in old_sets)
            c["events_mostly_dropped"] += sum(2 * len(s - kept) > len(s) for s in old_sets)
            if sorted(map(sorted, (s & kept for s in old_sets))) != sorted(map(sorted, new_sets)):
                c["runs_changed"] += 1
            seen = set().union(*old_sets) if old_sets else set()
            c["events_new"] += sum(not (s & seen) for s in new_sets)
    return out
