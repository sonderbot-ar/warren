"""A gap, note, warning or refusal as a stable code with parameters (front-end design principle
"no text hard-coded in logic"): the app owns the words; `text` is the English fallback.

The shape and its guard live in the kernel so every layer can raise coded refusals without
importing analysis (backlog #749); each layer keeps its own set of codes. Standard library only,
and no Warren package.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Coded:
    """A gap, note or warning as a stable code with parameters; `text` is an English fallback."""

    code: str
    params: dict
    text: str


def require_code(code: str | None, allowed: frozenset, kind: str) -> None:
    """Refuse a code outside its set (backlog #519): a `RuntimeError`, never an `assert` (which
    `python -O` drops) or a `ValueError` (which callers catch as a data refusal), because an
    unknown code is a slip in Warren's code that the app's text catalogue can't cover."""
    if code is not None and code not in allowed:
        raise RuntimeError(f"unknown {kind} code {code!r}")
