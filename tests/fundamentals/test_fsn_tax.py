"""The FSN tax tables adapter (backlog #943): filtering a zip, the cache, the zip for a filing
date, and the presented tables, on shapes taken from real 10-Ks (the design's review)."""

import gzip
import hashlib
import json
import zipfile
from datetime import UTC, date, datetime

import pytest

import domains.fundamentals.__main__ as fundamentals_cli
from domains.fundamentals import fsn_client, fsn_tax
from domains.fundamentals.fsn_client import FILE_URL, FsnError
from domains.fundamentals.fsn_tax import (
    PresentedLine,
    TaxFiltered,
    fetch_tax_file,
    filing_dates,
    filter_tax_zip,
    load_cached,
    presented_tables,
    read_cached,
    zip_for,
)

SUB = ["adsh", "cik", "name", "form", "period", "fy", "fp", "filed", "accepted"]
PRE = [
    "adsh", "report", "line", "stmt", "inpth", "rfile", "tag", "version", "prole", "plabel",
    "negating",
]  # fmt: skip
REN = [
    "adsh", "report", "rfile", "menucat", "shortname", "longname", "roleuri", "parentroleuri",
    "parentreport", "ultparentrpt",
]  # fmt: skip
CAL = ["adsh", "grp", "arc", "negative", "ptag", "pversion", "ctag", "cversion"]
NUM = [
    "adsh", "tag", "version", "ddate", "qtrs", "uom", "dimh", "iprx", "value",
    "footnote", "footlen", "dimn", "coreg", "durp", "datp", "dcml",
]  # fmt: skip
DIM = ["dimhash", "segments", "segt"]

STAT_AMT = fsn_tax.STATUTORY_AMOUNT
STAT_PCT = fsn_tax.STATUTORY_PERCENT
TOTAL_AMT = "IncomeTaxExpenseBenefit"
TOTAL_PCT = "EffectiveIncomeTaxRateContinuingOperations"
STATE = "IncomeTaxReconciliationStateAndLocalIncomeTaxes"
FOREIGN = "IncomeTaxReconciliationForeignIncomeTaxRateDifferential"
CREDIT = "IncomeTaxReconciliationTaxCreditsResearch"
OTHER = "IncomeTaxReconciliationOtherReconcilingItemsInternal"
STATE_AID = "EffectiveIncomeTaxRateReconciliationImpactOfTheStateAidDecisionAmount"
STD = "us-gaap/2024"
PLAIN = "0x00000000"
ACC = "0000320193-24-000123"
YEAR = date(2024, 9, 28)
M = 1_000_000.0


def _tsv(columns, rows):
    lines = ["\t".join(columns)]
    for row in rows:
        lines.append("\t".join(str(row.get(c, "")) for c in columns))
    return "\n".join(lines) + "\n"


# --- a small zip ---------------------------------------------------------------------------

K10 = "0000320193-19-000119"
K10A = "0000320193-19-000130"
EIGHT_K = "0000320193-19-000120"
QUARTERLY = "0000320193-19-000121"
OTHER_CIK = "0000999999-19-000001"
ONE_AXIS = "0xaaaa"
TWO_AXES = "0xbbbb"
UNUSED = "0xdddd"
CUSTOM_TAG = "EffectiveIncomeTaxRateReconciliationImpactOfTheStateAidDecisionAmount"


def _pre(adsh, report, line, tag, version="us-gaap/2019", negating="0"):
    return {
        "adsh": adsh, "report": report, "line": line, "tag": tag, "version": version,
        "plabel": f"label {tag}", "negating": negating,
    }  # fmt: skip


def _num(adsh, tag, value="1", **kw):
    row = {
        "adsh": adsh, "tag": tag, "version": "us-gaap/2019", "ddate": "20190930", "qtrs": "4",
        "uom": "USD", "dimh": PLAIN, "value": value, "dimn": "0", "dcml": "-6",
    }  # fmt: skip
    row.update(kw)
    return row


def make_zip(path, with_10q=False):
    subs = [
        {"adsh": K10, "cik": "320193", "form": "10-K", "period": "20190930", "fy": "2019",
         "fp": "FY", "filed": "20191031"},
        {"adsh": K10A, "cik": "320193", "form": "10-K/A", "filed": "20191115"},
        {"adsh": EIGHT_K, "cik": "320193", "form": "8-K", "filed": "20191030"},
        {"adsh": OTHER_CIK, "cik": "999999", "form": "10-K", "filed": "20191101"},
    ]  # fmt: skip
    if with_10q:
        subs.append({"adsh": QUARTERLY, "cik": "320193", "form": "10-Q", "filed": "20190801"})
    pres = []
    for adsh in (K10, K10A, EIGHT_K, OTHER_CIK, QUARTERLY):
        pres += [
            _pre(adsh, 5, 1, STAT_AMT),
            _pre(adsh, 5, 2, STATE),
            _pre(adsh, 5, 3, CUSTOM_TAG, version=adsh),
            _pre(adsh, 5, 4, TOTAL_AMT),
            _pre(adsh, 6, 1, "Revenues"),  # a report with no statutory line
            _pre(adsh, 6, 2, "NetIncomeLoss"),
        ]
    rens = [
        {"adsh": adsh, "report": r, "shortname": f"name {r}"}
        for adsh in (K10, EIGHT_K)
        for r in (5, 6)
    ]
    cals = [
        {"adsh": K10, "grp": "g", "arc": 1, "negative": "-1", "ptag": STATE,
         "pversion": "us-gaap/2019", "ctag": FOREIGN, "cversion": "us-gaap/2019"},
        {"adsh": K10, "grp": "g", "arc": 2, "negative": "1", "ptag": "Revenues",
         "pversion": "us-gaap/2019", "ctag": "NetIncomeLoss", "cversion": "us-gaap/2019"},
        {"adsh": EIGHT_K, "grp": "g", "arc": 1, "negative": "1", "ptag": STATE,
         "pversion": "us-gaap/2019", "ctag": FOREIGN, "cversion": "us-gaap/2019"},
    ]  # fmt: skip
    nums = [
        _num(K10, STAT_AMT, "100"),  # kept
        _num(K10, STATE, "5", dimh=ONE_AXIS, dimn="1"),  # one axis: kept
        _num(K10, STATE, "6", dimh=TWO_AXES, dimn="2"),  # two axes: kept
        _num(K10, CUSTOM_TAG, "9", version=K10),  # a custom tag: kept
        _num(K10, STAT_PCT, "0.21", uom="pure"),  # not presented in a kept report: dropped
        _num(K10, TOTAL_AMT, "7", uom="Rate"),  # Rate: kept
        _num(K10, STATE, "1", qtrs="1"),  # a quarter
        _num(K10, STATE, "1", uom="EUR"),  # another unit
        _num(K10, STATE, "1", coreg="Sub"),  # a co-registrant
        _num(K10, STATE, ""),  # no value
        _num(K10, "NetIncomeLoss", "3"),  # presented only in a report without a statutory line
        _num(K10A, STAT_AMT, "101"),  # a 10-K/A: kept
        _num(EIGHT_K, STAT_AMT, "102"),  # an 8-K
        _num(OTHER_CIK, STAT_AMT, "104"),  # outside the universe
    ]
    if with_10q:
        nums.append(_num(QUARTERLY, STAT_AMT, "103"))
    dims = [
        {"dimhash": PLAIN, "segments": ""},
        {"dimhash": ONE_AXIS, "segments": "IncomeTaxAuthority=ForeignCountry;"},
        {"dimhash": TWO_AXES, "segments": "A=B;C=D;"},
        {"dimhash": UNUSED, "segments": "Unused=Member;"},
    ]
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("sub.tsv", _tsv(SUB, subs))
        z.writestr("pre.tsv", _tsv(PRE, pres))
        z.writestr("ren.tsv", _tsv(REN, rens))
        z.writestr("cal.tsv", _tsv(CAL, cals))
        z.writestr("num.tsv", _tsv(NUM, nums))
        z.writestr("dim.tsv", _tsv(DIM, dims))
    return path


def test_filter_keeps_the_universes_annual_filings_and_their_tax_reports(tmp_path):
    subs, rens, pres, cals, nums, dims = filter_tax_zip(
        make_zip(tmp_path / "f.zip"), ["0000320193"]
    )
    # the 10-K and the 10-K/A of the universe; not the 8-K, the other company,
    assert sorted(s["adsh"] for s in subs) == [K10, K10A]
    assert {s["adsh"]: s["filed"] for s in subs}[K10] == "20191031"
    # only the report that presents a statutory tag, with its whole presentation
    assert {(r["adsh"], r["report"]) for r in pres} == {(K10, "5"), (K10A, "5")}
    assert [r["tag"] for r in pres if r["adsh"] == K10] == [STAT_AMT, STATE, CUSTOM_TAG, TOTAL_AMT]
    assert [(r["adsh"], r["report"], r["shortname"]) for r in rens] == [(K10, "5", "name 5")]
    # a calculation arc among the report's tags
    assert [(c["ptag"], c["ctag"], c["negative"]) for c in cals] == [(STATE, FOREIGN, "-1")]
    got = {(n["adsh"], n["tag"], n["version"], n["dimh"], n["uom"], n["value"]) for n in nums}
    assert got == {
        (K10, STAT_AMT, "us-gaap/2019", PLAIN, "USD", "100"),
        (K10, STATE, "us-gaap/2019", ONE_AXIS, "USD", "5"),
        (K10, STATE, "us-gaap/2019", TWO_AXES, "USD", "6"),
        (K10, CUSTOM_TAG, K10, PLAIN, "USD", "9"),
        (K10, TOTAL_AMT, "us-gaap/2019", PLAIN, "Rate", "7"),
        (K10A, STAT_AMT, "us-gaap/2019", PLAIN, "USD", "101"),
    }
    assert all(n["qtrs"] == "4" for n in nums)
    assert nums[0]["dcml"] == "-6"
    assert sorted(d["dimhash"] for d in dims) == sorted([PLAIN, ONE_AXIS, TWO_AXES])


def test_filter_leaves_out_a_10_q(tmp_path):
    subs, _, pres, _, nums, _ = filter_tax_zip(
        make_zip(tmp_path / "f.zip", with_10q=True), ["0000320193"]
    )
    assert sorted(s["adsh"] for s in subs) == [K10, K10A]
    assert QUARTERLY not in {r["adsh"] for r in pres} | {n["adsh"] for n in nums}


def test_filter_reads_a_cik_given_as_text_or_number(tmp_path):
    path = make_zip(tmp_path / "f.zip")
    assert filter_tax_zip(path, [320193])[0] == filter_tax_zip(path, ["0000320193"])[0]
    assert filter_tax_zip(path, [555])[0] == []


# --- the cache -----------------------------------------------------------------------------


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

    def now():
        return datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    got = fetch_tax_file("2019q4_notes", [320193], download, cache_dir=cache, now=now)
    assert calls == [FILE_URL.format(name="2019q4_notes")]
    assert got.url == FILE_URL.format(name="2019q4_notes")
    assert got.sha256 == hashlib.sha256(source.read_bytes()).hexdigest()
    assert got.size == source.stat().st_size
    assert got.fetched_at == "2026-12-01T12:00:00Z"
    assert got.ciks == [320193]
    assert got.rows() == {"subs": 2, "rens": 1, "pres": 8, "cals": 1, "nums": 6, "dims": 3}
    assert [p.name for p in cache.iterdir()] == ["2019q4_notes.json.gz"]  # no zip left
    assert read_cached("2019q4_notes", cache) == got
    assert read_cached("2020q1_notes", cache) is None
    with gzip.open(cache / "2019q4_notes.json.gz", "rt") as f:
        assert json.load(f)["sha256"] == got.sha256

    again = fetch_tax_file("2019q4_notes", [320193], download, cache_dir=cache)
    assert again == got and len(calls) == 1  # the cache is used
    fetch_tax_file("2019q4_notes", ["0000320193"], download, cache_dir=cache)
    assert len(calls) == 1  # the same company as text


def test_fetch_again_for_other_ciks_or_on_refresh(tmp_path):
    download, calls = _fake_download(make_zip(tmp_path / "source.zip"))
    cache = tmp_path / "cache"
    fetch_tax_file("2019q4_notes", [320193], download, cache_dir=cache)
    fetch_tax_file("2019q4_notes", [320193], download, cache_dir=cache, refresh=True)
    assert len(calls) == 2
    more = fetch_tax_file("2019q4_notes", [320193, 999999], download, cache_dir=cache)
    assert len(calls) == 3
    assert more.ciks == [320193, 999999]
    assert sorted(s["adsh"] for s in more.subs) == [K10, K10A, OTHER_CIK]
    fetch_tax_file("2019q4_notes", [999999, 320193], download, cache_dir=cache)
    assert len(calls) == 3  # the order of the CIKs does not matter


def test_a_broken_zip_is_an_error_and_leaves_nothing(tmp_path):
    def download(url, dest):
        dest.write_bytes(b"not a zip")

    cache = tmp_path / "cache"
    with pytest.raises(FsnError, match="not a readable FSN zip"):
        fetch_tax_file("2019q4_notes", [320193], download, cache_dir=cache)
    assert list(cache.iterdir()) == []


def test_load_cached_reads_every_file_oldest_first(tmp_path):
    download, _ = _fake_download(make_zip(tmp_path / "source.zip"))
    cache = tmp_path / "cache"
    for name in ("2020q1_notes", "2019q4_notes", "2026_02_notes", "2019q3_notes"):
        fetch_tax_file(name, [320193], download, cache_dir=cache)
    assert [f.name for f in load_cached(cache)] == [
        "2019q3_notes", "2019q4_notes", "2020q1_notes", "2026_02_notes",
    ]  # fmt: skip
    assert load_cached(tmp_path / "nothing") == []


# --- which zip, which dates ----------------------------------------------------------------

NAMES = [
    "2010q3_notes_0", "2019q3_notes", "2019q4_notes", "2025q3_notes", "2025_10_notes",
    "2026_02_notes",
]  # fmt: skip


@pytest.mark.parametrize(
    ("filed", "name"),
    [
        (date(2019, 8, 6), "2019q3_notes"),
        (date(2019, 7, 1), "2019q3_notes"),
        (date(2019, 9, 30), "2019q3_notes"),
        (date(2019, 10, 1), "2019q4_notes"),
        (date(2025, 9, 30), "2025q3_notes"),
        (date(2025, 10, 20), "2025_10_notes"),
        (date(2026, 2, 18), "2026_02_notes"),
        (date(2010, 8, 2), "2010q3_notes_0"),
        (date(2026, 3, 2), None),  # not on the listing
        (date(2018, 5, 1), None),
    ],
)
def test_the_zip_that_holds_a_filing(filed, name):
    assert zip_for(filed, NAMES) == name


def test_a_quarterly_file_is_not_taken_for_a_month_after_the_switch():
    assert zip_for(date(2025, 11, 5), ["2025q4_notes"]) is None
    assert zip_for(date(2019, 8, 6), ["2019_08_notes"]) is None


def test_filing_dates_are_those_of_annual_reports():
    doc = {
        "facts": {
            "us-gaap": {
                "A": {
                    "units": {
                        "USD": [
                            {"form": "10-K", "filed": "2020-02-15"},
                            {"form": "10-K/A", "filed": "2020-06-01"},
                            {"form": "10-Q", "filed": "2020-04-30"},
                            {"form": "8-K", "filed": "2020-03-01"},
                        ]
                    }
                },
                "B": {"units": {"pure": [{"form": "10-K", "filed": "2019-02-15"}]}},
            }
        }
    }
    assert filing_dates(doc) == {date(2020, 2, 15), date(2020, 6, 1), date(2019, 2, 15)}
    assert filing_dates({}) == set()


# --- the tables as presented ---------------------------------------------------------------


class Build:
    """Rows of one or more filings in the shape `filter_tax_zip` gives, for `presented_tables`."""

    def __init__(self):
        self.subs, self.rens, self.pres, self.cals, self.nums, self.dims = [], [], [], [], [], []

    def filing(self, adsh=ACC, filed="20241101", form="10-K", cik="320193"):
        self.subs.append({"adsh": adsh, "cik": cik, "form": form, "period": "", "fy": "", "fp": "",
                          "filed": filed})  # fmt: skip
        return adsh

    def report(self, adsh, number, name, *tags):
        """`tags`: a tag, or (tag, negating) or (tag, negating, version)."""
        self.rens.append({"adsh": adsh, "report": str(number), "shortname": name})
        for i, spec in enumerate(tags, 1):
            tag, negating, version = (spec, False, STD) if isinstance(spec, str) else (
                spec[0], spec[1], spec[2] if len(spec) > 2 else STD)  # fmt: skip
            self.pres.append({"adsh": adsh, "report": str(number), "line": str(i), "tag": tag,
                              "version": version, "plabel": f"{tag} label",
                              "negating": "1" if negating else "0"})  # fmt: skip

    def num(self, adsh, tag, value, version=STD, ddate="20240928", dimh=PLAIN, dimn=None,
            dcml="-6", uom="USD"):  # fmt: skip
        if dimn is None:
            dimn = "0" if dimh == PLAIN else "1"
        self.nums.append({"adsh": adsh, "tag": tag, "version": version, "ddate": ddate, "qtrs": "4",
                          "uom": uom, "dimh": dimh, "value": repr(float(value)), "dimn": dimn,
                          "dcml": dcml})  # fmt: skip

    def arc(self, adsh, parent, child, negative="0"):
        self.cals.append({"adsh": adsh, "ptag": parent, "pversion": STD, "ctag": child,
                          "cversion": STD, "negative": negative})  # fmt: skip

    def dim(self, h, segments):
        self.dims.append({"dimhash": h, "segments": segments})

    def build(self, name="2024q4_notes"):
        return TaxFiltered(name, "u", "x", 1, "t", [320193], self.subs, self.rens, self.pres,
                           self.cals, self.nums, self.dims)  # fmt: skip

    def tables(self, as_of=date(2025, 6, 30)):
        return presented_tables([self.build()], [320193], as_of)


def amount_table(b, adsh, statutory, lines, total, report=1, name="Income Taxes (Details)"):
    """A report of amounts: `lines` is [(tag, value in millions, negating)], values for YEAR."""
    b.report(adsh, report, name, STAT_AMT, *[(t, n) for t, _, n in lines], TOTAL_AMT)
    b.num(adsh, STAT_AMT, statutory * M)
    for tag, value, _ in lines:
        b.num(adsh, tag, value * M)
    b.num(adsh, TOTAL_AMT, total * M)


def percent_table(b, adsh, statutory, lines, total, report=1, name="Income Taxes (Details)"):
    b.report(adsh, report, name, STAT_PCT, *[(t, False) for t, _ in lines], TOTAL_PCT)
    b.num(adsh, STAT_PCT, statutory, uom="pure", dcml="3")
    for tag, value in lines:
        b.num(adsh, tag, value, uom="pure", dcml="3")
    b.num(adsh, TOTAL_PCT, total, uom="pure", dcml="3")


def test_apple_an_amount_table_with_a_custom_line_and_a_negating_credit():
    b = Build()
    adsh = b.filing()
    # report 52: the narrative, a statutory percent and no total: not a table
    b.report(
        adsh, 52, "Income Taxes (Details)", STAT_PCT, "EffectiveIncomeTaxRateReconciliationOther"
    )
    b.num(adsh, STAT_PCT, 0.21, uom="pure", dcml="3")
    b.num(adsh, "EffectiveIncomeTaxRateReconciliationOther", 0.01, uom="pure", dcml="3")
    # report 54: Computed expected tax to Provision for income taxes
    b.report(
        adsh, 54, "Income Taxes (Details)", STAT_AMT, STATE, (STATE_AID, False, adsh),
        (CREDIT, True), FOREIGN, TOTAL_AMT,
    )  # fmt: skip
    for tag, value, version in [
        (STAT_AMT, 25932, STD), (STATE, 1000, STD), (STATE_AID, 10246, adsh), (CREDIT, 1397, STD),
        (FOREIGN, -6032, STD), (TOTAL_AMT, 29749, STD),
    ]:  # fmt: skip
        b.num(adsh, tag, value * M, version=version)
    ((year, (t,)),) = b.tables().items()
    assert year == YEAR
    assert (t.report, t.report_name, t.kind) == (54, "Income Taxes (Details)", "amount")
    assert (t.statutory, t.total) == (25932 * M, 29749 * M)
    assert [x.tag for x in t.lines] == [STATE, STATE_AID, CREDIT, FOREIGN]
    aid = t.lines[1]
    assert aid.custom and aid.version == adsh and aid.value == 10246 * M
    assert not t.lines[0].custom
    credit = t.lines[2]
    assert credit.negating and credit.value == 1397 * M and credit.presented == -1397 * M
    assert t.adds_up and t.own_rest == pytest.approx(0, abs=1)
    assert t.presented_sum == pytest.approx(t.total)
    assert not t.ambiguous and (t.nested, t.unmatched, t.two_axis, t.repeats) == ((), (), (), ())
    assert (t.accession_no, t.form, t.filed_at) == (ACC, "10-K", date(2024, 11, 1))


def test_a_table_that_does_not_add_up_says_so():
    b = Build()
    adsh = b.filing()
    amount_table(b, adsh, 100, [(STATE, 10, False)], 120)
    (t,) = b.tables()[YEAR]
    assert not t.adds_up and t.own_rest == pytest.approx(10 * M)
    amount_table(b := Build(), b.filing(), 100, [(STATE, 10, False)], 110.4)
    assert b.tables()[YEAR][0].adds_up  # within the rounding: 0.4 million


def test_pg_a_percent_table_beside_a_narrative_report_of_mixed_kinds():
    b = Build()
    adsh = b.filing()
    percent_table(
        b, adsh, 0.21,
        [("A", -0.005), ("B", -0.003), ("C", -0.038), ("D", 0.228), ("E", 0.0), ("F", -0.045)],
        0.347, report=20, name="INCOME TAXES (Details)",
    )  # fmt: skip
    # one of PG's percents is filed in the unit Rate
    for n in b.nums:
        if n["tag"] == "C":
            n["uom"] = "Rate"
    # report 65: a statutory percent, then an amount total: the kinds differ
    b.report(adsh, 65, "INCOME TAXES (Details)", STAT_PCT, STATE, TOTAL_AMT)
    b.num(adsh, STATE, 5 * M)
    b.num(adsh, TOTAL_AMT, 30 * M)
    ((_, (t,)),) = b.tables().items()
    assert (t.report, t.kind) == (20, "percent")
    assert [x.tag for x in t.lines] == list("ABCDEF")
    assert t.lines[2].value == -0.038 and t.lines[4].value == 0.0
    assert t.statutory == 0.21 and t.total == 0.347
    assert t.presented_sum == pytest.approx(0.347)
    assert t.adds_up and not t.ambiguous


def test_exxon_a_member_that_is_the_sum_of_the_others_counts_alone():
    b = Build()
    adsh = b.filing()
    b.report(adsh, 3, "Income Taxes (Details)", STAT_AMT, FOREIGN, TOTAL_AMT)
    b.num(adsh, STAT_AMT, 1000 * M)
    b.num(adsh, TOTAL_AMT, 5212 * M)
    for h, name, value in [
        ("0x01", "ForeignCountry", 4212), ("0x02", "AE", 3405), ("0x03", "QA", -552),
        ("0x04", "Other", 1359),
    ]:  # fmt: skip
        b.dim(h, f"IncomeTaxAuthority={name};")
        b.num(adsh, FOREIGN, value * M, dimh=h)
    ((_, (t,)),) = b.tables().items()
    (line,) = t.lines
    assert line.value == 4212 * M and line.member == "IncomeTaxAuthority=ForeignCountry"
    assert line.label.endswith("[IncomeTaxAuthority=ForeignCountry]")
    assert t.adds_up


def test_members_with_no_total_among_them_all_count():
    b = Build()
    adsh = b.filing()
    b.report(adsh, 3, "Income Taxes (Details)", STAT_AMT, FOREIGN, TOTAL_AMT)
    b.num(adsh, STAT_AMT, 1000 * M)
    b.num(adsh, TOTAL_AMT, 1000 * M + 100 * M + 30 * M)
    for h, name, value in [("0x01", "US", 100), ("0x02", "UK", 30)]:
        b.dim(h, f"Country={name};")
        b.num(adsh, FOREIGN, value * M, dimh=h)
    (t,) = b.tables()[YEAR]
    assert sorted(x.value for x in t.lines) == [30 * M, 100 * M]
    assert t.adds_up


def test_coca_cola_a_value_with_no_axis_beside_members_that_are_not_its_parts():
    b = Build()
    adsh = b.filing()
    b.report(adsh, 3, "Income Taxes (Details)", STAT_AMT, OTHER, TOTAL_AMT)
    b.num(adsh, STAT_AMT, 1000 * M)
    b.num(adsh, OTHER, 23 * M)
    b.num(adsh, TOTAL_AMT, (1000 + 23 + 30 + 192) * M)
    for h, name, value in [("0x01", "PuertoRico", 30), ("0x02", "Ireland", 192)]:
        b.dim(h, f"Country={name};")
        b.num(adsh, OTHER, value * M, dimh=h)
    (t,) = b.tables()[YEAR]
    assert sorted(x.value for x in t.lines) == [23 * M, 30 * M, 192 * M]
    assert [x.member for x in t.lines].count("") == 1
    assert t.adds_up


def test_a_value_with_no_axis_that_equals_its_members_counts_once():
    b = Build()
    adsh = b.filing()
    b.report(adsh, 3, "Income Taxes (Details)", STAT_AMT, OTHER, TOTAL_AMT)
    b.num(adsh, STAT_AMT, 1000 * M)
    b.num(adsh, OTHER, 222 * M)
    b.num(adsh, TOTAL_AMT, 1222 * M)
    for h, name, value in [("0x01", "PuertoRico", 30), ("0x02", "Ireland", 192)]:
        b.dim(h, f"Country={name};")
        b.num(adsh, OTHER, value * M, dimh=h)
    (t,) = b.tables()[YEAR]
    (line,) = t.lines
    assert line.value == 222 * M and line.member == ""
    assert t.adds_up


def test_jnj_subtotals_from_calculation_arcs_with_negative_children():
    b = Build()
    adsh = b.filing()
    lines = [(OTHER, 1601, False), ("ChildA", 999, False), ("ChildB", 522, False),
             ("ChildC", 80, False), (STATE, 50, False)]  # fmt: skip
    amount_table(b, adsh, 1000, lines, 1000 + 1601 + 50)
    for child in ("ChildA", "ChildB", "ChildC"):
        b.arc(adsh, OTHER, child, negative="1")
    (t,) = b.tables()[YEAR]
    assert [x.tag for x in t.lines] == [OTHER, STATE]
    assert t.nested == ("ChildA", "ChildB", "ChildC")
    assert t.unmatched == ()
    assert t.adds_up


def test_a_subtotal_that_is_not_its_sub_lines_is_named_and_every_line_counts():
    b = Build()
    adsh = b.filing()
    lines = [(OTHER, 1700, False), ("ChildA", 999, False), ("ChildB", 522, False),
             ("ChildC", 80, False)]  # fmt: skip
    amount_table(b, adsh, 1000, lines, 1000 + 1700 + 999 + 522 + 80)
    for child in ("ChildA", "ChildB", "ChildC"):
        b.arc(adsh, OTHER, child)
    (t,) = b.tables()[YEAR]
    assert len(t.lines) == 4 and t.nested == () and t.unmatched == (OTHER,)
    assert t.adds_up


def test_a_subtotal_found_from_the_run_after_it_when_that_makes_the_table_add_up():
    b = Build()
    adsh = b.filing()
    lines = [("SUB", 0.05), ("A", 0.03), ("B", 0.01), ("C", 0.01), ("D", 0.02)]
    percent_table(b, adsh, 0.21, lines, 0.28)  # .21 + .05 + .02: the run is inside SUB
    (t,) = b.tables()[YEAR]
    assert [x.tag for x in t.lines] == ["SUB", "D"]
    assert t.nested == ("A", "B", "C")
    assert t.adds_up


def test_a_run_is_not_a_subtotal_when_the_table_adds_up_without_it():
    b = Build()
    adsh = b.filing()
    lines = [("SUB", 0.05), ("A", 0.03), ("B", 0.01), ("C", 0.01), ("D", 0.02)]
    percent_table(b, adsh, 0.21, lines, 0.33)  # every line is its own
    (t,) = b.tables()[YEAR]
    assert len(t.lines) == 5 and t.nested == ()
    assert t.adds_up


def test_a_repeated_fact_with_the_same_value_counts_once():
    b = Build()
    adsh = b.filing()
    amount_table(b, adsh, 1000, [(STATE, 10, False)], 1010)
    b.num(adsh, STATE, 10 * M)  # filed again, the same
    (t,) = b.tables()[YEAR]
    assert [x.value for x in t.lines] == [10 * M]
    assert t.repeats == () and not t.ambiguous and t.adds_up


def test_a_repeated_fact_with_another_value_is_named_and_the_year_ambiguous():
    b = Build()
    adsh = b.filing()
    amount_table(b, adsh, 1000, [(STATE, 10, False)], 1010)
    b.num(adsh, STATE, 11 * M)
    (t,) = b.tables()[YEAR]
    assert t.repeats == (STATE,) and t.ambiguous
    assert [x.value for x in t.lines] == [10 * M]  # the first is counted


def test_of_two_reports_the_one_with_more_valued_lines_wins():
    b = Build()
    adsh = b.filing()
    amount_table(b, adsh, 1000, [(STATE, 10, False)], 1010, report=10)
    b.report(adsh, 11, "Income Taxes (Details)", STAT_AMT, STATE, FOREIGN, TOTAL_AMT)
    b.num(adsh, FOREIGN, 5 * M)
    (t,) = b.tables()[YEAR]
    assert t.report == 11 and len(t.lines) == 2 and not t.ambiguous


def test_a_tie_between_two_reports_is_marked_ambiguous():
    b = Build()
    adsh = b.filing()
    amount_table(b, adsh, 1000, [(STATE, 10, False)], 1010, report=10)
    amount_table(b, adsh, 1000, [(STATE, 10, False)], 1010, report=11)
    (t,) = b.tables()[YEAR]
    assert len(b.tables()[YEAR]) == 1 and t.ambiguous


def test_a_report_with_a_line_valued_for_other_years_only_is_left_out_of_a_year():
    b = Build()
    adsh = b.filing()
    amount_table(b, adsh, 1000, [(STATE, 10, False)], 1010)
    b.num(adsh, STAT_AMT, 900 * M, ddate="20230930")
    b.num(adsh, TOTAL_AMT, 900 * M, ddate="20230930")
    tables = b.tables()
    assert sorted(tables) == [YEAR]  # 2023 has no line valued: no table


def test_a_10_k_filed_after_as_of_is_not_read():
    b = Build()
    old = b.filing(ACC, "20241101")
    amount_table(b, old, 1000, [(STATE, 10, False)], 1010)
    new = b.filing("0000320193-25-000099", "20251101")
    amount_table(b, new, 1000, [(STATE, 20, False)], 1020)
    for n in b.nums:
        if n["adsh"] == new:
            n["ddate"] = "20250927"
    assert [t.accession_no for ts in b.tables(date(2025, 6, 30)).values() for t in ts] == [ACC]
    assert b.tables(date(2024, 10, 31)) == {}
    both = b.tables(date(2025, 11, 1))
    assert sorted(both) == [YEAR, date(2025, 9, 27)]


def test_two_tables_of_one_year_come_oldest_filing_first():
    b = Build()
    amount_table(b, b.filing("0000320193-24-000001", "20241101"), 1000, [(STATE, 10, False)], 1010)
    amount_table(b, b.filing("0000320193-25-000002", "20250301", "10-K/A"), 1000,
                 [(STATE, 12, False)], 1012)  # fmt: skip
    # the second filing's rows carry the same year
    (first, second) = b.tables()[YEAR]
    assert (first.form, second.form) == ("10-K", "10-K/A")
    assert (first.filed_at, second.filed_at) == (date(2024, 11, 1), date(2025, 3, 1))


def test_a_company_outside_the_universe_is_not_read():
    b = Build()
    amount_table(b, b.filing(cik="999999"), 1000, [(STATE, 10, False)], 1010)
    assert b.tables() == {}


def test_a_10_q_is_not_read():
    b = Build()
    amount_table(b, b.filing(form="10-Q"), 1000, [(STATE, 10, False)], 1010)
    assert b.tables() == {}


def test_a_value_on_two_axes_is_named_and_not_counted():
    b = Build()
    adsh = b.filing()
    amount_table(b, adsh, 1000, [(STATE, 10, False)], 1010)
    b.dim("0x09", "Country=US;Segment=Retail;")
    b.num(adsh, STATE, 7 * M, dimh="0x09", dimn="2")
    (t,) = b.tables()[YEAR]
    assert [x.value for x in t.lines] == [10 * M]
    assert t.two_axis == (f"{STATE} [Country=US;Segment=Retail]",)
    assert t.adds_up


def test_a_table_with_a_total_next_to_the_statutory_line_has_no_lines_between_and_is_none():
    b = Build()
    adsh = b.filing()
    b.report(adsh, 1, "Income Taxes (Details)", STAT_AMT, TOTAL_AMT)
    b.num(adsh, STAT_AMT, 1000 * M)
    b.num(adsh, TOTAL_AMT, 1000 * M)
    assert b.tables() == {}


def test_a_line_as_a_presented_line_reads_custom_from_its_version():
    custom = PresentedLine("T", ACC, "label", True, 5.0)
    standard = PresentedLine("T", "us-gaap/2024", "label", False, 5.0)
    assert custom.custom and not standard.custom
    assert custom.presented == -5.0 and standard.presented == 5.0


def test_the_fetch_command_reads_its_arguments():
    args = fundamentals_cli.build_parser().parse_args(["tax-tables", "fetch", "--refresh"])
    assert args.func is fundamentals_cli.cmd_tax_tables_fetch and args.refresh is True
    args = fundamentals_cli.build_parser().parse_args(["tax-tables", "fetch"])
    assert args.refresh is False


def test_the_fetch_command_fetches_each_zip_that_holds_a_filing(company, monkeypatch, capsys):
    from tests.analysis.conftest import companyfacts

    class Same:
        def __enter__(self):
            return company

        def __exit__(self, *exc):
            return False

    doc = companyfacts()
    fetched = []

    def fake_fetch(name, ciks, download, refresh=False):
        fetched.append((name, list(ciks), refresh))
        return TaxFiltered(name, "u", "x", 1, "t", [1], [], [], [], [], [], [])

    import domains.fundamentals.tax_reconciliation as source

    monkeypatch.setattr(fundamentals_cli, "get_db_connection", lambda: Same())
    monkeypatch.setattr(fsn_client, "http_downloader", lambda: None)
    monkeypatch.setattr(fsn_client, "list_files", lambda download: ["2020q1_notes"])
    monkeypatch.setattr(fsn_tax, "fetch_tax_file", fake_fetch)
    monkeypatch.setattr(source, "company_facts_document", lambda cik: doc)
    assert fundamentals_cli.main(["tax-tables", "fetch", "--refresh"]) == 0
    assert [(n, r) for n, _, r in fetched] == [("2020q1_notes", True)]
    out = capsys.readouterr().out
    assert "2020q1_notes: " in out
    assert "no notes data set on the SEC's listing for filings dated" in out


def test_a_running_subtotal_printed_mid_table_is_left_out_when_that_makes_it_add_up():
    """Caterpillar FY2008-FY2014 print "Total of taxes at statutory rate plus increases and
    decreases" between the lines: the statutory line plus every line above it."""
    b = Build()
    running = "IncomeTaxReconciliationTotalOfStatutoryAmountPlusIncreasesAndDecreases"
    amount_table(b, b.filing(), 1000, [(STATE, 10, False), (running, 1010, False),
                                       (OTHER, 5, False)], 1015)  # fmt: skip
    ((table,),) = b.tables().values()
    assert table.adds_up
    assert [x.tag for x in table.lines] == [STATE, OTHER]
    assert running in table.nested


def test_a_line_equal_to_the_lines_above_stays_when_the_table_adds_up_with_it():
    b = Build()
    amount_table(b, b.filing(), 1000, [(STATE, 10, False), (OTHER, 1010, False)], 2020)
    ((table,),) = b.tables().values()
    assert table.adds_up and [x.tag for x in table.lines] == [STATE, OTHER]


@pytest.mark.parametrize(
    "day, month_end",
    [
        (date(2019, 9, 28), date(2019, 9, 30)),  # Apple's 52-week year
        (date(2017, 1, 1), date(2016, 12, 31)),  # J&J's year that ends in January
        (date(2026, 1, 31), date(2026, 1, 31)),
        (date(2019, 12, 15), date(2019, 11, 30)),
        (date(2019, 12, 16), date(2019, 12, 31)),
    ],
)
def test_the_sec_rounds_a_period_end_to_the_nearest_month_end(day, month_end):
    from domains.fundamentals.fsn_tax import nearest_month_end

    assert nearest_month_end(day) == month_end
