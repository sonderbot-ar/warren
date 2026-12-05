"""The SEC's Financial Statement and Notes data sets (FSN): revenue facts with their XBRL axes.

EDGAR's company facts drop every fact that sits on an XBRL axis, so revenue by product, segment
or region never reaches Warren through them (backlog #472). The SEC publishes the same filings,
dimensions included, as FSN zips: one a quarter from 2009 to 2025 Q3, one a month since then.
Each zip is 15 MB to 350 MB; this adapter downloads one, keeps only the universe's 10-K and 10-Q
revenue rows with at most two axes, writes them to a small gzipped file under
data/raw/edgar/fsn/ with a sidecar (url, fetch time, the zip's SHA-256 and size, row counts), and
deletes the zip. The SEC's `filed` date on each filing is what makes the rows point in time.

All HTTP goes through `Downloader`, so tests pass a fake one.
"""

import csv
import gzip
import hashlib
import io
import json
import os
import re
import tempfile
import time
import zipfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import requests

from shared_kernel.config import RAW_EDGAR_DIR, sec_user_agent

LISTING_URL = (
    "https://www.sec.gov/data-research/sec-markets-data/financial-statement-notes-data-sets"
)
FILE_URL = "https://www.sec.gov/files/dera/data/financial-statement-notes-data-sets/{name}.zip"
FSN_DIR = RAW_EDGAR_DIR / "fsn"
# The first file on the SEC's listing is 2009q1_notes (checked dec.05.2026): a --since before
# 2009 can only be a typo, such as 0018-03 (backlog #744).
FIRST_MONTH = "2009-01"

# 10-K and 10-Q filings and their amendments, as the companyfacts ingest keeps (ingest.FORMS).
FORMS = frozenset({"10-K", "10-Q", "10-K/A", "10-Q/A"})
QUARTERS = frozenset({1, 4})  # a quarter or a fiscal year; half years and nine months are left
# A plain total, one axis, or two: since ASU 2023-07 most filers tag segment revenue on the
# segment axis and ConsolidationItems=OperatingSegments together (the read layer decides).
MAX_DIMENSIONS = 2

# The columns kept in the filtered file, one table per prefix.
SUB_COLUMNS = ("adsh", "cik", "form", "period", "fy", "fp", "filed")
NUM_COLUMNS = (
    "adsh", "tag", "version", "ddate", "qtrs", "uom", "dimh", "iprx", "value", "dimn", "dcml",
)  # fmt: skip
DIM_COLUMNS = ("dimhash", "segments", "segt")  # segt 1: the SEC cut the segments text short

_NAME = re.compile(r"notes-data-sets/((?:\d{4}q[1-4]|\d{4}_\d{2})_notes(?:_\d)?)\.zip")


class FsnError(RuntimeError):
    """A file could not be listed, downloaded or read."""


def file_names(listing_html: str) -> list[str]:
    """The zip names on the SEC's listing page, oldest first, without `.zip` (three 2010 names
    carry a `_0` or `_1` suffix, so names are read from the page, never built)."""
    names = list(dict.fromkeys(_NAME.findall(listing_html)))
    return sorted(names, key=file_period)


def file_period(name: str) -> str:
    """'2019q4_notes' -> '2019-12', '2026_10_notes' -> '2026-10': the last month a file covers,
    for sorting and for `--since`."""
    head = name.split("_notes")[0]
    if "q" in head:
        year, quarter = head.split("q")
        return f"{year}-{int(quarter) * 3:02d}"
    year, month = head.split("_")
    return f"{year}-{month}"


Downloader = Callable[[str, Path], None]


def http_downloader(user_agent: str | None = None, sleep=time.sleep) -> Downloader:
    """Stream a URL to a file with the User-Agent SEC requires, retrying busy servers."""
    agent = user_agent or sec_user_agent()

    def download(url: str, dest: Path) -> None:
        for attempt in range(5):
            try:
                with requests.get(url, headers={"User-Agent": agent}, stream=True, timeout=60) as r:
                    if r.status_code in (429, 500, 502, 503, 504) and attempt < 4:
                        sleep(2**attempt)
                        continue
                    r.raise_for_status()
                    with open(dest, "wb") as f:
                        for chunk in r.iter_content(chunk_size=1 << 20):
                            f.write(chunk)
                    return
            except (requests.ConnectionError, requests.Timeout):
                if attempt == 4:
                    raise
                sleep(2**attempt)

    return download


@dataclass(frozen=True)
class Filtered:
    """What one FSN zip gave: its filtered rows and where they came from."""

    name: str
    url: str
    sha256: str
    size: int
    fetched_at: str
    ciks: list[int]  # what the rows were filtered for: a cached file filtered for other
    tags: list[str]  # companies or tags is fetched again
    subs: list[dict]
    nums: list[dict]
    dims: list[dict]

    def meta(self) -> dict:
        return {
            "name": self.name,
            "url": self.url,
            "sha256": self.sha256,
            "size": self.size,
            "fetched_at": self.fetched_at,
            "ciks": self.ciks,
            "tags": self.tags,
            "rows": {"sub": len(self.subs), "num": len(self.nums), "dim": len(self.dims)},
        }


def _rows(archive: zipfile.ZipFile, member: str) -> Iterator[dict]:
    with archive.open(member) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="")
        yield from csv.DictReader(text, delimiter="\t", quoting=csv.QUOTE_NONE)


def _is_standard(version: str) -> bool:
    """A us-gaap release ('us-gaap/2019'), not the filing's own extension (its accession)."""
    return version.startswith("us-gaap/")


def filter_zip(
    path: Path, ciks: Iterable[str | int], tags: Iterable[str]
) -> tuple[list[dict], list[dict], list[dict]]:
    """The universe's 10-K and 10-Q filings in one FSN zip, their revenue rows (us-gaap `tags`
    without prefix, USD, a quarter or a year, at most two axes) and those rows' axes."""
    wanted_ciks = {int(c) for c in ciks}
    wanted_tags = set(tags)
    with zipfile.ZipFile(path) as archive:
        subs = [
            {k: r[k] for k in SUB_COLUMNS}
            for r in _rows(archive, "sub.tsv")
            if r["form"] in FORMS and r["cik"].isdigit() and int(r["cik"]) in wanted_ciks
        ]
        filings = {s["adsh"] for s in subs}
        nums = []
        for r in _rows(archive, "num.tsv"):
            if (
                r["adsh"] in filings
                and r["tag"] in wanted_tags
                and _is_standard(r["version"])
                and r["uom"] == "USD"
                and r["qtrs"].isdigit()
                and int(r["qtrs"]) in QUARTERS
                and r["dimn"].isdigit()
                and int(r["dimn"]) <= MAX_DIMENSIONS
                and r["value"] != ""
                and not r.get("coreg")  # a co-registrant's figure is not the company's own
            ):
                nums.append({k: r[k] for k in NUM_COLUMNS})
        hashes = {n["dimh"] for n in nums}
        dims = [
            {k: r[k] for k in DIM_COLUMNS}
            for r in _rows(archive, "dim.tsv")
            if r["dimhash"] in hashes
        ]
    return subs, nums, dims


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def cached_path(name: str, cache_dir: Path = FSN_DIR) -> Path:
    return Path(cache_dir) / f"{name}.json.gz"


def read_cached(name: str, cache_dir: Path = FSN_DIR) -> Filtered | None:
    path = cached_path(name, cache_dir)
    if not path.exists():
        return None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        data = json.load(f)
    return Filtered(**data)


def _write_cached(filtered: Filtered, cache_dir: Path) -> None:
    path = cached_path(filtered.name, cache_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "wb") as raw, gzip.open(raw, "wt", encoding="utf-8") as f:
        json.dump(filtered.__dict__, f)
    os.replace(tmp, path)


def fetch_file(
    name: str,
    ciks: Iterable[str | int],
    tags: Iterable[str],
    download: Downloader,
    cache_dir: Path = FSN_DIR,
    refresh: bool = False,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Filtered:
    """One FSN zip, filtered and cached; the cached copy is used unless `refresh`. The zip is
    downloaded to a temporary file and deleted once filtered."""
    wanted_ciks = sorted({int(c) for c in ciks})
    wanted_tags = sorted(set(tags))
    cached = None if refresh else read_cached(name, cache_dir)
    if cached is not None and cached.ciks == wanted_ciks and cached.tags == wanted_tags:
        return cached
    url = FILE_URL.format(name=name)
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=cache_dir, suffix=".zip.tmp")
    os.close(fd)
    zip_path = Path(tmp)
    try:
        fetched_at = now().strftime("%Y-%m-%dT%H:%M:%SZ")
        download(url, zip_path)
        try:
            subs, nums, dims = filter_zip(zip_path, wanted_ciks, wanted_tags)
        except (zipfile.BadZipFile, KeyError) as exc:
            raise FsnError(f"{name}: not a readable FSN zip ({exc})") from exc
        filtered = Filtered(
            name=name,
            url=url,
            sha256=_sha256(zip_path),
            size=zip_path.stat().st_size,
            fetched_at=fetched_at,
            ciks=wanted_ciks,
            tags=wanted_tags,
            subs=subs,
            nums=nums,
            dims=dims,
        )
    finally:
        zip_path.unlink(missing_ok=True)
    _write_cached(filtered, cache_dir)
    return filtered


def list_files(download: Downloader, cache_dir: Path = FSN_DIR) -> list[str]:
    """Read the SEC's listing page now (it changes monthly) and return its zip names."""
    Path(cache_dir).mkdir(parents=True, exist_ok=True)
    page = Path(cache_dir) / "listing.html"
    download(LISTING_URL, page)
    names = file_names(page.read_text(encoding="utf-8", errors="replace"))
    if not names:
        raise FsnError(f"no FSN zip names found on {LISTING_URL}")
    return names
