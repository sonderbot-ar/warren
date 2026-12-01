-- 0024: revenue by product, segment and region (backlog #472), from the SEC's Financial
-- Statement and Notes data sets (domains/fundamentals/fsn_client.py). One row per revenue fact
-- with at most two XBRL axes, as filed; the read layer decides which axes it shows.
-- `period_end` is the FSN's `ddate`, which the SEC rounds to the nearest month end, so it is not
-- checked against `filed_at`: point in time rests on `filed_at`, the filing's own date.

CREATE TABLE revenue_part_files (
    name        TEXT PRIMARY KEY,                -- e.g. '2019q4_notes', '2026_10_notes'
    url         TEXT NOT NULL,
    sha256      TEXT NOT NULL,                   -- of the zip as downloaded
    size        INTEGER NOT NULL,
    fetched_at  TEXT NOT NULL,
    rows        INTEGER NOT NULL                 -- rows this file added (0 when all were known)
);

CREATE TABLE revenue_part_facts (
    cik           TEXT NOT NULL,                 -- zero-padded, as in companies
    accession_no  TEXT NOT NULL,
    form          TEXT NOT NULL CHECK (form IN ('10-K', '10-Q', '10-K/A', '10-Q/A')),
    filed_at      TEXT NOT NULL,
    xbrl_concept  TEXT NOT NULL,                 -- e.g. 'us-gaap:Revenues'
    period_end    TEXT NOT NULL,
    quarters      INTEGER NOT NULL CHECK (quarters IN (1, 4)),
    segments      TEXT NOT NULL,                 -- FSN text, e.g. 'ProductOrService=IPhone;'; '' = total
    dimensions    INTEGER NOT NULL CHECK (dimensions BETWEEN 0 AND 2),
    value         REAL NOT NULL,                 -- dollars
    decimals      INTEGER,                       -- FSN dcml: -6 = rounded to millions; NULL = INF
    source_file   TEXT NOT NULL REFERENCES revenue_part_files (name),
    PRIMARY KEY (cik, accession_no, xbrl_concept, period_end, quarters, segments)
);

CREATE INDEX ix_revenue_part_facts_cik ON revenue_part_facts (cik, filed_at);
