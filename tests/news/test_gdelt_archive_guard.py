"""The `bad_zip` catch stays around the in-memory unzip only (backlog #883, from #882 review).

`gdelt.ARCHIVE_ERRORS` holds broad errors (`OSError`, `RuntimeError`, `ValueError`). That is safe
only while the `try` in `read_file` that catches them wraps the three in-memory zip calls and
nothing else: anything moved inside it (a decode, a parse, a file or network read) would turn its
own faults into a false `bad_zip`. These tests read `read_file`'s source and fail if that `try`
grows.
"""

import ast
import inspect
import lzma
import textwrap
import zipfile
import zlib

import pytest

from domains.news import gdelt

# Every call the guarded `try` may make: open the bytes held in memory as a zip, list it, check
# there is one member, read it.
ALLOWED_CALLS = {
    "zipfile.ZipFile",
    "io.BytesIO",
    "archive.namelist",
    "len",
    "ValueError",
    "archive.read",
}
# Calls are checked by name; an attribute read (such as `entry.payload_name`) is not a call, so a
# new property on `MasterEntry` that reads a file would not be caught here. It is a frozen
# dataclass with no properties today.
# Statements inside the `with`: the list, the one-member check, the read.
MAX_WITH_STATEMENTS = 3


def guard_problems(source: str) -> list[str]:
    """What is wrong with the `try` that catches `ARCHIVE_ERRORS` in a `read_file` source."""
    tree = ast.parse(textwrap.dedent(source))
    guarded = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Try)
        and any(
            handler.type is not None and "ARCHIVE_ERRORS" in ast.unparse(handler.type)
            for handler in node.handlers
        )
    ]
    if len(guarded) != 1:
        return [f"{len(guarded)} try blocks catch ARCHIVE_ERRORS, expected 1"]
    block = guarded[0]
    problems = []
    if ast.unparse(block.handlers[0].type) != "ARCHIVE_ERRORS":
        problems.append(f"the handler catches {ast.unparse(block.handlers[0].type)}")
    if len(block.handlers) != 1:
        problems.append(f"{len(block.handlers)} handlers, expected 1")
    if block.orelse or block.finalbody:
        problems.append("an else or finally clause")
    if len(block.body) != 1 or not isinstance(block.body[0], ast.With):
        problems.append("the try body is not one `with` statement")
    elif len(block.body[0].body) > MAX_WITH_STATEMENTS:
        problems.append(
            f"{len(block.body[0].body)} statements in the with, at most {MAX_WITH_STATEMENTS}"
        )
    calls = {
        ast.unparse(node.func)
        for statement in block.body
        for node in ast.walk(statement)
        if isinstance(node, ast.Call)
    }
    problems += [f"call outside the unzip: {name}" for name in sorted(calls - ALLOWED_CALLS)]
    opens = [
        node
        for statement in block.body
        for node in ast.walk(statement)
        if isinstance(node, ast.Call) and ast.unparse(node.func) == "zipfile.ZipFile"
    ]
    if [ast.unparse(node) for node in opens] != ["zipfile.ZipFile(io.BytesIO(content))"]:
        problems.append("the zip is not opened once from the bytes in memory")
    return problems


def test_the_bad_zip_catch_wraps_only_the_in_memory_unzip():
    assert guard_problems(inspect.getsource(gdelt.read_file)) == []


GOOD = """
def read_file(content, entry):
    check_md5(content, entry)
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            names = archive.namelist()
            if len(names) != 1:
                raise ValueError("x")
            raw = archive.read(names[0])
    except ARCHIVE_ERRORS as error:
        raise BadArchive("x") from error
    text = raw.decode("utf-8", errors="replace")
"""


def test_archive_errors_is_the_reviewed_list():
    # The #879 list, each checked against `zipfile` on built archives; a broader error here
    # (Exception, a GdeltError) would turn other faults into a false bad_zip.
    assert gdelt.ARCHIVE_ERRORS == (
        zipfile.BadZipFile,
        zlib.error,
        lzma.LZMAError,
        OSError,
        EOFError,
        RuntimeError,
        ValueError,
    )


def test_only_read_file_catches_archive_errors():
    tree = ast.parse(inspect.getsource(gdelt))
    catching = [
        function.name
        for function in ast.walk(tree)
        if isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef)
        for node in ast.walk(function)
        if isinstance(node, ast.ExceptHandler)
        and node.type is not None
        and "ARCHIVE_ERRORS" in ast.unparse(node.type)
    ]
    assert catching == ["read_file"]


def test_the_guard_passes_the_shape_it_protects():
    assert guard_problems(GOOD) == []


@pytest.mark.parametrize(
    ("before", "after", "problem"),
    [
        (  # the decode moved inside the try
            "            raw = archive.read(names[0])\n",
            '            raw = archive.read(names[0])\n            text = raw.decode("utf-8")\n',
            "statements in the with",
        ),
        (  # a parse call inside the with
            "            raw = archive.read(names[0])\n",
            "            raw = parse_row(archive.read(names[0]), entry.url)\n",
            "call outside the unzip: parse_row",
        ),
        (  # the MD5 check moved inside the try
            "    try:\n",
            "    try:\n        check_md5(content, entry)\n",
            "the try body is not one `with` statement",
        ),
        (  # a second try catching the same broad errors
            '    text = raw.decode("utf-8", errors="replace")\n',
            "    try:\n        pass\n    except ARCHIVE_ERRORS:\n        pass\n",
            "2 try blocks catch ARCHIVE_ERRORS",
        ),
        (  # the zip opened from a path instead of the bytes
            "zipfile.ZipFile(io.BytesIO(content))",
            "zipfile.ZipFile(entry.url)",
            "not opened once from the bytes in memory",
        ),
        (  # a broader handler
            "    except ARCHIVE_ERRORS as error:\n",
            "    except ARCHIVE_ERRORS + (Exception,) as error:\n",
            "the handler catches",
        ),
        (  # a finally clause
            '        raise BadArchive("x") from error\n',
            '        raise BadArchive("x") from error\n    finally:\n        download()\n',
            "an else or finally clause",
        ),
    ],
)
def test_the_guard_fails_when_the_try_grows(before, after, problem):
    assert before in GOOD
    problems = guard_problems(GOOD.replace(before, after, 1))
    assert any(problem in p for p in problems), problems
