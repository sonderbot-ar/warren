"""The FSN adapter (backlog #472): listing, filtering and the cache, on a zip built in the test."""

import hashlib
import zipfile
from datetime import UTC, datetime

import pytest

from domains.fundamentals import fsn_client
from domains.fundamentals.fsn_client import (
    FILE_URL,
    FsnError,
    fetch_file,
    file_names,
    file_period,
    filter_zip,
    read_cached,
)

SUB = ["adsh", "cik", "name", "form", "period", "fy", "fp", "filed", "accepted"]
NUM = [
    "adsh", "tag", "version", "ddate", "qtrs", "uom", "dimh", "iprx", "value",
    "footnote", "footlen", "dimn", "coreg", "durp", "datp", "dcml",
]  # fmt: skip
DIM = ["dimhash", "segments", "segt"]

AAPL_10K = "0000320193-19-000119"
AAPL_8K = "0000320193-19-000120"
OTHER_10K = "0000999999-19-000001"
PLAIN = "0x00000000"
IPHONE = "0xaaaa"
EUROPE = "0xbbbb"
TWO_AXES = "0xcccc"
THREE_AXES = "0xeeee"


def _tsv(columns, rows):
    lines = ["\t".join(columns)]
    for row in rows:
        lines.append("\t".join(str(row.get(c, "")) for c in columns))
    return "\n".join(lines) + "\n"


def _num(adsh, tag="RevenueFromContractWithCustomerExcludingAssessedTax", **kw):
    row = {
        "adsh": adsh,
        "tag": tag,
        "version": "us-gaap/2019",
        "ddate": "20190930",
        "qtrs": "4",
        "uom": "USD",
        "dimh": PLAIN,
        "value": "260174000000.0000",
        "dimn": "0",
        "dcml": "-6",
    }
    row.update(kw)
    return row


def make_zip(path):
    subs = [
        {"adsh": AAPL_10K, "cik": "320193", "form": "10-K", "period": "20190930", "fy": "2019",
         "fp": "FY", "filed": "20191031"},
        {"adsh": AAPL_8K, "cik": "320193", "form": "8-K", "filed": "20191030"},
        {"adsh": OTHER_10K, "cik": "999999", "form": "10-K", "filed": "20191101"},
    ]  # fmt: skip
    nums = [
        _num(AAPL_10K),  # kept: the plain total
        _num(AAPL_10K, dimh=IPHONE, dimn="1", value="142381000000"),  # kept: one axis
        _num(AAPL_10K, dimh=EUROPE, dimn="1", value="60288000000"),  # kept
        _num(AAPL_10K, dimh=TWO_AXES, dimn="2", value="1"),  # two axes: kept
        _num(AAPL_10K, dimh=THREE_AXES, dimn="3", value="2"),  # three: left out
        _num(AAPL_10K, version=AAPL_10K),  # the filing's own tag: left out
        _num(AAPL_10K, uom="EUR"),  # not USD
        _num(AAPL_10K, qtrs="2"),  # a half year
        _num(AAPL_10K, tag="NetIncomeLoss"),  # not a revenue tag
        _num(AAPL_10K, coreg="Sub"),  # a co-registrant's figure
        _num(AAPL_8K),  # an 8-K
        _num(OTHER_10K),  # outside the universe
    ]
    dims = [
        {"dimhash": PLAIN, "segments": ""},
        {"dimhash": IPHONE, "segments": "ProductOrService=IPhone;"},
        {"dimhash": EUROPE, "segments": "BusinessSegments=EuropeSegment;"},
        {
            "dimhash": TWO_AXES,
            "segments": "BusinessSegments=EuropeSegment;ProductOrService=IPhone;",
        },
        {"dimhash": THREE_AXES, "segments": "A=B;C=D;E=F;"},
        {"dimhash": "0xdddd", "segments": "Unused=Member;"},
    ]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("sub.tsv", _tsv(SUB, subs))
        z.writestr("num.tsv", _tsv(NUM, nums))
        z.writestr("dim.tsv", _tsv(DIM, dims))
    return path


TAGS = {"Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax"}


def test_filter_keeps_only_universe_revenue_rows_with_at_most_one_axis(tmp_path):
    subs, nums, dims = filter_zip(make_zip(tmp_path / "f.zip"), ["0000320193"], TAGS)
    assert [s["adsh"] for s in subs] == [AAPL_10K]
    assert subs[0]["filed"] == "20191031"
    assert [(n["dimh"], n["value"]) for n in nums] == [
        (PLAIN, "260174000000.0000"),
        (IPHONE, "142381000000"),
        (EUROPE, "60288000000"),
        (TWO_AXES, "1"),
    ]
    assert nums[0]["dcml"] == "-6"
    assert sorted(d["dimhash"] for d in dims) == sorted([PLAIN, IPHONE, EUROPE, TWO_AXES])


def test_file_names_come_from_the_page_oldest_first():
    page = (
        '<a href="/files/dera/data/financial-statement-notes-data-sets/2026_10_notes.zip">'
        '<a href="/files/dera/data/financial-statement-notes-data-sets/2025q3_notes.zip">'
        '<a href="/files/dera/data/financial-statement-notes-data-sets/2010q3_notes_0.zip">'
        '<a href="/files/dera/data/financial-statement-notes-data-sets/2025q3_notes.zip">'
        '<a href="/files/other/2024_financial_statements.zip">'
    )
    assert file_names(page) == ["2010q3_notes_0", "2025q3_notes", "2026_10_notes"]
    assert file_period("2010q1_notes_1") == "2010-03"
    assert file_period("2026_01_notes") == "2026-01"


def _fake_download(source):
    calls = []

    def download(url, dest):
        calls.append(url)
        dest.write_bytes(source.read_bytes())

    return download, calls


def test_fetch_caches_the_filtered_rows_and_deletes_the_zip(tmp_path):
    source = make_zip(tmp_path / "source.zip")
    download, calls = _fake_download(source)
    cache = tmp_path / "cache"
    now = lambda: datetime(2026, 12, 1, 12, 0, tzinfo=UTC)  # noqa: E731
    got = fetch_file("2019q4_notes", [320193], TAGS, download, cache_dir=cache, now=now)
    assert calls == [FILE_URL.format(name="2019q4_notes")]
    assert got.sha256 == hashlib.sha256(source.read_bytes()).hexdigest()
    assert got.size == source.stat().st_size
    assert got.fetched_at == "2026-12-01T12:00:00Z"
    assert got.meta()["rows"] == {"sub": 1, "num": 4, "dim": 4}
    assert [p.name for p in cache.iterdir()] == ["2019q4_notes.json.gz"]  # no zip left
    assert read_cached("2019q4_notes", cache) == got
    again = fetch_file("2019q4_notes", [320193], TAGS, download, cache_dir=cache)
    assert again == got and len(calls) == 1  # the cache is used
    fetch_file("2019q4_notes", [320193], TAGS, download, cache_dir=cache, refresh=True)
    assert len(calls) == 2
    # a cached file filtered for other companies or tags is fetched again
    more = fetch_file("2019q4_notes", [320193, 999999], TAGS, download, cache_dir=cache)
    assert len(calls) == 3 and [s["adsh"] for s in more.subs] == [AAPL_10K, OTHER_10K]
    fetch_file("2019q4_notes", [320193, 999999], {"Revenues"}, download, cache_dir=cache)
    assert len(calls) == 4


def test_a_broken_zip_is_an_error_and_leaves_nothing(tmp_path):
    def download(url, dest):
        dest.write_bytes(b"not a zip")

    cache = tmp_path / "cache"
    with pytest.raises(FsnError, match="not a readable FSN zip"):
        fetch_file("2019q4_notes", [320193], TAGS, download, cache_dir=cache)
    assert list(cache.iterdir()) == []


def test_list_files_reads_the_page(tmp_path):
    def download(url, dest):
        assert url == fsn_client.LISTING_URL
        dest.write_text(
            'href="/files/dera/data/financial-statement-notes-data-sets/2019q4_notes.zip"'
        )

    assert fsn_client.list_files(download, tmp_path) == ["2019q4_notes"]

    def empty(url, dest):
        dest.write_text("<html></html>")

    with pytest.raises(FsnError, match="no FSN zip names"):
        fsn_client.list_files(empty, tmp_path)
