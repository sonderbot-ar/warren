"""Small helpers shared by Warren's command lines, which only call the engine (Decision 11).

`day` is the argparse type for every day typed on a command line (`--as-of`, `--actuals-as-of`,
`--from`, `--to`, `--end`), so a mistyped date is a usage error, refused before any database work
(backlogs #735, #738).
"""

import argparse
import re
from datetime import date

_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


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
