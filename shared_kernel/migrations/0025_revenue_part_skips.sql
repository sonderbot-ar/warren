-- 0025: counts of revenue rows a Financial Statement and Notes file gave but Warren could not
-- store (backlog #680 item 4). Today one reason: `unknown_dimensions`, a row whose dimension
-- hash has no row in the file's `dim` table, so its axes are unknown. Only counts are kept:
-- nothing could show a row whose axes are unknown. A reload of a file replaces its counts.

CREATE TABLE revenue_part_skips (
    source_file   TEXT NOT NULL REFERENCES revenue_part_files (name),
    cik           TEXT NOT NULL,                 -- zero-padded, as in revenue_part_facts
    accession_no  TEXT NOT NULL,
    filed_at      TEXT NOT NULL,
    period_end    TEXT NOT NULL,                 -- the FSN's month-rounded ddate
    quarters      INTEGER NOT NULL CHECK (quarters IN (1, 4)),
    reason        TEXT NOT NULL CHECK (reason IN ('unknown_dimensions')),
    rows          INTEGER NOT NULL CHECK (rows > 0),  -- facts, after the iprx deduplication
    PRIMARY KEY (source_file, accession_no, period_end, quarters, reason)
);

CREATE INDEX ix_revenue_part_skips_cik ON revenue_part_skips (cik, filed_at);
