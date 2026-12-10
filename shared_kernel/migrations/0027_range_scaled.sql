-- foreign_keys: off
-- 0027: the scaled range (backlog #125, #785 item 5 part 2c) becomes a stored pool beside M9's
-- pooled and own. SQLite can't change a CHECK in place, so range_results is rebuilt with the
-- wider check and five columns for the target company's scale; every stored row is copied
-- unchanged, with the new columns NULL. Design: docs/designs/backlog-785-scaled-stored.md.

CREATE TABLE range_results_new (
    build_id        TEXT NOT NULL REFERENCES range_builds (build_id),
    subject_kind    TEXT NOT NULL CHECK (subject_kind IN ('origin', 'case')),
    subject_id      TEXT NOT NULL,                   -- origin_id or case_id
    run_id          TEXT NOT NULL REFERENCES runs (run_id),
    as_of           TEXT NOT NULL,
    variant         TEXT NOT NULL CHECK (variant IN ('baseline', 'with_shocks', 'llm_named',
                                                     'llm_masked')),
    pool            TEXT NOT NULL CHECK (pool IN ('pooled', 'own', 'scaled')),
    item            TEXT NOT NULL CHECK (item IN ('revenue', 'ebit')),
    period          TEXT NOT NULL,
    period_end      TEXT,
    horizon         INTEGER NOT NULL CHECK (horizon BETWEEN 1 AND 4),
    forecast        REAL NOT NULL,                   -- the baseline, or the shocked p50
    n_errors        INTEGER NOT NULL,                -- scaled: the rescaled pairs
    n_quarters      INTEGER NOT NULL,                -- distinct actual quarters behind the errors
                                                     -- (scaled: of every known pair, left-out
                                                     -- ones included)
    p10             REAL,
    p50             REAL,
    p90             REAL,
    actual          REAL,
    actual_revenue  REAL,
    seed            INTEGER,
    status          TEXT NOT NULL CHECK (status IN ('ok', 'no_history', 'missing')),
    scale           REAL,                            -- scaled: the target's typical miss, floored
    scale_raw       REAL,                            -- scaled: the same before the floor
    scale_pairs     INTEGER,                         -- scaled: its own pairs behind the scale
    scale_quarters  INTEGER,                         -- scaled: their distinct quarters
    left_out        INTEGER,                         -- scaled: known pairs with no own scale
    PRIMARY KEY (build_id, subject_kind, subject_id, variant, pool, item, period)
);

INSERT INTO range_results_new (build_id, subject_kind, subject_id, run_id, as_of, variant, pool,
    item, period, period_end, horizon, forecast, n_errors, n_quarters, p10, p50, p90, actual,
    actual_revenue, seed, status)
SELECT build_id, subject_kind, subject_id, run_id, as_of, variant, pool, item, period, period_end,
    horizon, forecast, n_errors, n_quarters, p10, p50, p90, actual, actual_revenue, seed, status
FROM range_results;
DROP TABLE range_results;
ALTER TABLE range_results_new RENAME TO range_results;
