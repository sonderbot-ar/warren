-- 0029: a news file read under an older alias set that GDELT no longer serves (backlog #877).
-- One row per file and alias set: the server answered that the file is gone (404 or 410) when
-- Warren tried to read it again under that alias set, so it can never be matched with it. The
-- file keeps its `ok` row and the rows it holds; an event run's window counts its slot as read
-- under that alias set, and the pipeline report says so. A new table only; no row changes.
-- This is the second table that refers to news_files (after article_sightings): any later
-- rebuild of news_files (the 0011 and 0028 pattern) must keep these rows valid.

CREATE TABLE news_files_gone (
    file_url        TEXT NOT NULL REFERENCES news_files (file_url),
    aliases_sha256  TEXT NOT NULL,                      -- the alias set the file can't be read with
    checked_at      TEXT NOT NULL,                      -- the first 404, UTC
    PRIMARY KEY (file_url, aliases_sha256)
);
