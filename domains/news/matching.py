"""Which Phase 1 company an article is about (M5): aliases as data, one rule, no model.

Aliases come from two places: the EDGAR names stored in `companies.aliases_json` and the
hand-kept `aliases.csv` (common names, consolidated subsidiaries, and exclusions for different
companies that share words). Every alias is normalised the same way as the text it is compared
with. Methods, strongest first:

1. `org_exact`: a GDELT organisation equals an include alias.
2. `org_subsidiary`: it equals a subsidiary alias in force on the sighting's date.
3. `title_alias`: no organisation matched, and the title contains an include alias as a whole
   phrase once every exclude phrase in it is masked ("Apple Daily" is not Apple).

An exclusion acts on the string it names, never on the article: a Coca-Cola story that mentions
Coca-Cola FEMSA still matches Coca-Cola.

A match says the company is mentioned, not that the article is about it. The headline rule
(`about_headline`, Step 6) decides which matched articles feed events: the headline names the
company and isn't boilerplate (a holdings notice, a market wrap, a shopping list, a research
listing). It reads stored titles, so it never changes a match and never re-reads a file.
"""

import csv
import functools
import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

ALIASES_PATH = Path(__file__).parent / "aliases.csv"
HEADLINES_PATH = Path(__file__).parent / "headlines.csv"
HEADLINE_EXCLUDES_PATH = Path(__file__).parent / "headline_excludes.txt"
HEADLINE_NOTICES_PATH = Path(__file__).parent / "headline_notices.txt"
# Part of the rule's hash: change it when `about_headline` changes. Every version stays loadable,
# so a stored event run rebuilds under the rule it was made with (`load_headline_rule(version=)`).
# 1: names and boilerplate phrases (M5 Step 6). 2: also holdings notices (backlog #867).
HEADLINE_RULE_VERSION = 2
HEADLINE_RULE_VERSIONS = (1, 2)
# When version 2 became the default (the merge of v0.10.148): a pipeline started before it, and
# checkpointed before it recorded its rule, read version 1 (backlog #892).
HEADLINE_RULE_2_FROM = datetime(2026, 12, 15, 11, 12, 7, tzinfo=UTC)
# A number in a notice phrase (`<n>`), after `normalise`: "1,873" is "1 873", "$41.66 Million" is
# "41 66 million", "$1.2M" is "1 2m"; URL words keep no digits, so a bare unit counts too.
NUMBER = (
    r"(?:[0-9]+(?: [0-9]+)*(?:k|m|mn|b|bn)?(?: (?:thousand|million|billion))?"
    r"|thousand|million|billion)"
)
MIN_ALIAS_LENGTH = 4  # keeps `pg`, `ko`, `cat` out: they are common words
LEGAL_SUFFIXES = {"inc", "corp", "corporation", "co", "company", "ltd", "plc", "et", "al"}
METHODS = ("org_exact", "org_subsidiary", "title_alias")  # strongest first


class AliasError(ValueError):
    """The alias file can't be used as it is."""


def normalise(text: str) -> str:
    """Lowercase; `&` is `and`; punctuation a space; legal suffixes and a leading `the` off."""
    words = re.sub(r"[^a-z0-9]+", " ", text.lower().replace("&", " and ")).split()
    while words and words[-1] in LEGAL_SUFFIXES:
        words.pop()
    if words and words[0] == "the":
        words.pop(0)
    return " ".join(words)


@dataclass(frozen=True)
class Alias:
    cik: str
    alias: str  # normalised
    kind: str  # include | subsidiary | exclude
    start: date | None = None  # a subsidiary counts from this date


@dataclass(frozen=True)
class AliasSet:
    aliases: tuple[Alias, ...]
    sha256: str  # changes when any alias changes: files matched under another set are re-read

    def of_kind(self, kind: str) -> list[Alias]:
        return [a for a in self.aliases if a.kind == kind]


def load_aliases(conn: sqlite3.Connection, path: Path = ALIASES_PATH) -> AliasSet:
    ciks = {r["ticker"]: r["cik"] for r in conn.execute("SELECT ticker, cik FROM companies")}
    out: dict[tuple[str, str, str], Alias] = {}
    for row in conn.execute("SELECT cik, aliases_json FROM companies ORDER BY cik"):
        for name in json.loads(row["aliases_json"]):
            alias = normalise(name)
            if len(alias) >= MIN_ALIAS_LENGTH:
                out[(row["cik"], alias, "include")] = Alias(row["cik"], alias, "include")
    with open(path, newline="") as f:
        for line, row in enumerate(csv.DictReader(f), start=2):
            ticker, kind = row["ticker"].strip(), row["kind"].strip()
            alias = normalise(row["alias"])
            if ticker not in ciks:
                raise AliasError(f"{path.name} line {line}: {ticker} is not an ingested company")
            if kind not in ("include", "subsidiary", "exclude"):
                raise AliasError(f"{path.name} line {line}: unknown kind {kind!r}")
            if len(alias) < MIN_ALIAS_LENGTH:
                raise AliasError(f"{path.name} line {line}: {alias!r} is too short to match safely")
            start = date.fromisoformat(row["from"]) if row["from"].strip() else None
            out[(ciks[ticker], alias, kind)] = Alias(ciks[ticker], alias, kind, start)
    aliases = tuple(sorted(out.values(), key=lambda a: (a.cik, a.kind, a.alias)))
    digest = hashlib.sha256(
        json.dumps([[a.cik, a.alias, a.kind, str(a.start)] for a in aliases]).encode()
    ).hexdigest()
    return AliasSet(aliases, digest)


def _contains(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", text) is not None


def match(
    organisations: tuple[str, ...], title: str | None, seen_on: date, aliases: AliasSet
) -> dict[str, str]:
    """{cik: strongest method} for one sighting."""
    found: dict[str, str] = {}

    def add(cik: str, method: str) -> None:
        if cik not in found or METHODS.index(method) < METHODS.index(found[cik]):
            found[cik] = method

    orgs = {normalise(o) for o in organisations}
    for a in aliases.of_kind("include"):
        if a.alias in orgs:
            add(a.cik, "org_exact")
    for a in aliases.of_kind("subsidiary"):
        if a.alias in orgs and (a.start is None or seen_on >= a.start):
            add(a.cik, "org_subsidiary")
    if title:
        text = normalise(title)
        for a in aliases.of_kind("exclude"):
            text = re.sub(rf"(?<![a-z0-9]){re.escape(a.alias)}(?![a-z0-9])", " ", text)
        for a in aliases.of_kind("include"):
            if a.cik not in found and _contains(text, a.alias):
                add(a.cik, "title_alias")
    return found


@dataclass(frozen=True)
class HeadlineRule:
    names: dict[str, tuple[tuple[str, date | None], ...]]  # cik: (name, counts from)
    excludes: tuple[str, ...]
    sha256: str  # stored with each event run, so a changed rule can't pass as the same run
    notices: tuple[str, ...] = ()  # regex sources of trade phrases (version 2 on)
    tickers: tuple[tuple[str, str], ...] = ()  # (cik, ticker as `normalise` writes it)
    version: int = 1


def load_headline_rule(
    conn: sqlite3.Connection,
    aliases: AliasSet,
    path: Path = HEADLINES_PATH,
    excludes_path: Path = HEADLINE_EXCLUDES_PATH,
    notices_path: Path = HEADLINE_NOTICES_PATH,
    version: int = HEADLINE_RULE_VERSION,
) -> HeadlineRule:
    """Each company's headline names (include and subsidiary aliases, short forms), the
    boilerplate phrases and, from version 2, the holdings-notice phrases. An older version gives
    the rule, and the hash, that version stored."""
    if version not in HEADLINE_RULE_VERSIONS:
        raise ValueError(f"unknown headline rule version {version}")
    ciks = {r["ticker"]: r["cik"] for r in conn.execute("SELECT ticker, cik FROM companies")}
    names: dict[str, set[tuple[str, date | None]]] = {}
    for a in aliases.aliases:
        if a.kind in ("include", "subsidiary"):
            names.setdefault(a.cik, set()).add((a.alias, a.start))
    with open(path, newline="") as f:
        for line, row in enumerate(csv.DictReader(f), start=2):
            ticker, name = row["ticker"].strip(), normalise(row["name"])
            if ticker not in ciks:
                raise AliasError(f"{path.name} line {line}: {ticker} is not an ingested company")
            if len(name) < 2:
                raise AliasError(f"{path.name} line {line}: {name!r} is too short")
            names.setdefault(ciks[ticker], set()).add((name, None))
    excludes = sorted(
        {
            normalise(line)
            for line in excludes_path.read_text().splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }
        - {""}
    )
    frozen = {cik: tuple(sorted(v, key=lambda n: (n[0], str(n[1])))) for cik, v in names.items()}
    parts = [version, aliases.sha256, excludes,
             sorted([cik, n, str(d)] for cik, v in frozen.items() for n, d in v)]  # fmt: skip
    if version == 1:  # exactly what version 1 hashed, so its stored runs still rebuild
        return HeadlineRule(frozen, tuple(excludes), _sha(parts), version=1)
    notices = load_notices(notices_path)
    # a ticker shorter than two letters would be a common word or initial: never a listing
    tickers = tuple(sorted((cik, normalise(t)) for t, cik in ciks.items() if len(t) >= 2))
    digest = _sha([*parts, list(notices), [list(t) for t in tickers]])
    return HeadlineRule(frozen, tuple(excludes), digest, notices, tickers, version)


def headline_rules(conn: sqlite3.Connection, aliases: AliasSet) -> dict[str, HeadlineRule]:
    """Every rule version under these aliases, by hash: a stored run rebuilds under its own."""
    rules = (load_headline_rule(conn, aliases, version=v) for v in HEADLINE_RULE_VERSIONS)
    return {r.sha256: r for r in rules}


class RuleNotFound(ValueError):
    """An event run that is not stored, or whose headline rule no version gives today."""


def run_rule(conn: sqlite3.Connection, event_run_id: str, aliases: AliasSet) -> HeadlineRule | None:
    """The headline rule a stored event run read: the version whose hash it stored, or None for
    a run clustered with no rule (as `cluster.rebuild` reads it). One lookup for the pipeline
    (backlog #892) and the commands that run outside it (backlog #899)."""
    row = conn.execute(
        "SELECT params_json FROM event_runs WHERE event_run_id = ?", (event_run_id,)
    ).fetchone()
    if row is None:
        raise RuleNotFound(f"no event run {event_run_id[:12]}")
    sha = json.loads(row["params_json"]).get("headlines_sha256")
    if sha is None:
        return None
    rule = headline_rules(conn, aliases).get(sha)
    if rule is None:
        raise RuleNotFound(
            f"event run {event_run_id[:12]} read a headline rule no version gives "
            "today (the alias set or a rule file changed), so its news can't be read again"
        )
    return rule


def _sha(parts: list) -> str:
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()


def load_notices(path: Path = HEADLINE_NOTICES_PATH) -> tuple[str, ...]:
    """The holdings-notice phrases as regex sources, sorted. A line is words after `normalise`;
    `<n>` stands for a number (`NUMBER`) and `a|b` for either word; `#` starts a comment."""
    out = set()
    for line, raw in enumerate(path.read_text().splitlines(), start=1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        words = []
        for token in raw.split():
            if token == "<n>":
                words.append(NUMBER)
                continue
            options = [normalise(o) for o in token.split("|")]
            if any(not o or " " in o for o in options):
                raise AliasError(f"{path.name} line {line}: {token!r} is not a word or a|b")
            words.append(options[0] if len(options) == 1 else f"(?:{'|'.join(options)})")
        if all(w == NUMBER for w in words):
            raise AliasError(f"{path.name} line {line}: a phrase needs a word")
        out.add(" ".join(words))
    return tuple(sorted(out))


def is_notice(rule: HeadlineRule, cik: str, title: str | None) -> bool:
    """A holdings or insider notice (version 2 on): the headline reports a trade in the stock (a
    phrase from `headline_notices.txt`) and names the stock by the company's own ticker, as a word
    once normalised: "(NYSE:CAT)" and "$CAT" become "nyse cat" and "cat", URL words glue it to
    the exchange ("nysecat"). Another company's ticker is not this company's listing: "Johnson &
    Johnson Sells 52,332 Shares of CVRx (NASDAQ:CVRX)" is J&J acting, and passes."""
    if not rule.notices or not title:
        return False
    text = normalise(title)
    if not any(p.search(text) for p in _notice_patterns(rule.notices)):
        return False
    return any(p.search(text) for p in _ticker_patterns(rule.tickers, cik))


@functools.lru_cache(maxsize=8)
def _notice_patterns(notices: tuple[str, ...]) -> tuple[re.Pattern, ...]:
    """The notice phrases compiled once per rule (backlog #890), each searched as before."""
    return tuple(re.compile(rf"(?<![a-z0-9]){p}(?![a-z0-9])") for p in notices)


@functools.lru_cache(maxsize=256)
def _ticker_patterns(tickers: tuple[tuple[str, str], ...], cik: str) -> tuple[re.Pattern, ...]:
    """A company's own ticker patterns, compiled once per rule and company (backlog #890)."""
    return tuple(
        re.compile(rf"(?<![a-z0-9])(?:nyse|nasdaq)?{re.escape(t)}(?![a-z0-9])")
        for c, t in tickers
        if c == cik
    )


def about_headline(rule: HeadlineRule, cik: str, title: str | None, seen_on: date) -> bool:
    """The headline names the company (an `s` may follow: possessives, URL plurals) and isn't
    boilerplate or, from version 2, a holdings notice. An article with no headline fails."""
    text = normalise(title or "")
    if not text or any(_contains(text, phrase) for phrase in rule.excludes):
        return False
    if is_notice(rule, cik, title):
        return False
    return any(
        re.search(rf"(?<![a-z0-9]){re.escape(name)}s?(?![a-z0-9])", text)
        for name, start in rule.names.get(cik, ())
        if start is None or seen_on >= start
    )
