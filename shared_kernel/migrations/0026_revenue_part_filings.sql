-- 0026: each revenue-part filing's own period as the SEC states it (backlog #719 item 2), from the
-- `sub` table of the Financial Statement and Notes data sets (fsn_client.SUB_COLUMNS). Revenue
-- parts used to infer a filing's period from the latest `period_end` among its rows; the SEC's
-- `period` (balance-sheet date) replaces that guess when ordering a same-day amendment after its
-- original. `prevrpt` is never stored: the SEC sets it as of the data set's later cut-off.

CREATE TABLE revenue_part_filings (
    accession_no  TEXT PRIMARY KEY,
    cik           TEXT NOT NULL,                 -- zero-padded, as in revenue_part_facts
    form          TEXT NOT NULL CHECK (form IN ('10-K', '10-Q', '10-K/A', '10-Q/A')),
    filed_at      TEXT NOT NULL,
    period        TEXT NOT NULL,                 -- ISO date; month ends in every filing seen
    fy            INTEGER,                       -- as the SEC gives it (can be off a year, #316)
    fp            TEXT,                          -- 'FY', 'Q1'..'Q4'; as the SEC gives it
    source_file   TEXT NOT NULL REFERENCES revenue_part_files (name)
);

CREATE INDEX ix_revenue_part_filings_cik ON revenue_part_filings (cik, filed_at);
