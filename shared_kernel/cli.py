"""Small helpers shared by Warren's command lines, which only call the engine (Decision 11).

`day` is the argparse type for every day typed on a command line (`--as-of`, `--actuals-as-of`,
`--from`, `--to`, `--end`), so a mistyped date is a usage error, refused before any database work
(backlogs #735, #738). `utc_instant` and `month` do the same for the two dates that are not days:
`run-grid --since` and `revenue-parts fetch --since` (backlog #741). `month_from` adds a first
month to `month`, for a source that starts on a known date (backlog #744).
"""

import argparse
import re
from collections.abc import Callable
from datetime import UTC, date, datetime

_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_INSTANT = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z")
_YEAR = re.compile(r"[0-9]{4}")
_MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")


def _now() -> datetime:
    """The clock `utc_instant` checks against; tests pin it."""
    return datetime.now(UTC)


def day(text: str) -> date:
    """A typed day: exactly YYYY-MM-DD in ASCII digits, and a real calendar day.

    Stricter than `date.fromisoformat`, which also reads `20191201` or `2019-W48-7`. An empty
    value is refused too: leave the option out to get its default.
    """
    try:
        if _DAY.fullmatch(text):
            return date.fromisoformat(text)
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(f"expected YYYY-MM-DD, got {text!r}")


def utc_instant(text: str) -> str:
    """A typed UTC time: exactly YYYY-MM-DDTHH:MM:SSZ, a real time, and not in the future.

    The form `llm_calls.created_at` is stored in, so `grid_run.spent_usd` can compare text with
    text; the text is returned unchanged. A future time is refused: no AI call is made after it
    yet, so the spend counted would be $0 and the spending cap would not hold.
    """
    try:
        if _INSTANT.fullmatch(text):
            instant = datetime.fromisoformat(text[:-1]).replace(tzinfo=UTC)
            if instant > _now():
                raise argparse.ArgumentTypeError(
                    f"{text!r} is in the future: AI spend since then is always $0, "
                    "so the cap would not hold"
                )
            return text
    except ValueError:
        pass
    raise argparse.ArgumentTypeError(f"expected YYYY-MM-DDTHH:MM:SSZ (UTC), got {text!r}")


def year(text: str) -> int:
    """A typed year: exactly four ASCII digits (backlog #789's `--from-year` and `--to-year`)."""
    if _YEAR.fullmatch(text):
        return int(text)
    raise argparse.ArgumentTypeError(f"expected YYYY, got {text!r}")


def month(text: str) -> str:
    """A typed month: exactly YYYY-MM in ASCII digits, month 01 to 12; returned unchanged."""
    if _MONTH.fullmatch(text):
        return text
    raise argparse.ArgumentTypeError(f"expected YYYY-MM, got {text!r}")


def month_from(first: str, why: str) -> Callable[[str], str]:
    """A month type that also refuses any month before `first` (YYYY-MM), saying `why`.

    `month` checks the form first, so the two texts compare in time order.
    """
    month(first)

    def checked(text: str) -> str:
        if month(text) < first:
            raise argparse.ArgumentTypeError(f"{text!r} is before {first}: {why}")
        return text

    checked.__name__ = "month"
    checked.__qualname__ = f"month_from({first!r})"
    return checked
