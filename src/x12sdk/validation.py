"""
validation.py

Checking a file, with the answer in words: valid or not, and for an invalid
file, where in the loop hierarchy each problem is and what it is.

    x12sdk-validate claims.837 remit.835

    claims.837: valid — 1 transaction (837, 005010X222A2), 12 claims
    remit.835: INVALID
      loop 2000 #1 › loop 2100 #3: Claim Amount 9161.47 != Service Line Total 161.47

The rules are the library's: every model validator applies, from code values
and required segments to segment counts, HL linkage and claim and remittance
balancing. Problems are reported without echoing the file's content back.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import re
import stat
import sys
from dataclasses import asdict, dataclass, field
from typing import Any, List, Optional, Sequence, Tuple

from pydantic import ValidationError

from .io import X12ModelReader
from .parsing import X12ParseException
from .support import (
    _path_as_read,
    _read_x12_from_stdin,
    is_x12_data,
    is_x12_file,
)

#: The exceptions reading a file can raise for bad input, as opposed to bugs.
#: X12ParseException is the parser's own report that it could not place a
#: segment, so it is bad input too and must not escape as a traceback.
READ_ERRORS = (ValidationError, ValueError, KeyError, IndexError, X12ParseException)


@dataclass(frozen=True)
class Problem:
    """One reason a file is invalid."""

    location: str  # dotted model path, e.g. loop_2000a.0.loop_2000b.0.clm_segment
    where: str  # the same, in words: loop 2000A #1 › loop 2000B #1 › CLM segment
    message: str


@dataclass(frozen=True)
class Transaction:
    transaction_set: str
    control_number: Optional[str]
    implementation: Optional[str]
    claims: Optional[int]


@dataclass(frozen=True)
class CheckResult:
    """The outcome of checking one source."""

    valid: bool
    transactions: List[Transaction] = field(default_factory=list)
    problems: List[Problem] = field(default_factory=list)


def _where(parts: Sequence[Any]) -> str:
    words: List[str] = []
    for part in parts:
        if isinstance(part, int):
            if words:
                words[-1] += f" #{part + 1}"
            continue
        name = str(part)
        loop = re.fullmatch(r"loop_(\w+)", name)
        segment = re.fullmatch(r"(\w+?)_segment", name)
        if loop:
            words.append(f"loop {loop.group(1).upper()}")
        elif segment:
            words.append(f"{segment.group(1).upper()} segment")
        else:
            words.append(name.replace("_", " "))
    return " › ".join(words) or "file"


def problems(error: Exception) -> List[Problem]:
    """The problems behind a failed read, in words, without the file content."""
    if isinstance(error, ValidationError):
        found = []
        for detail in error.errors(include_input=False, include_url=False):
            message = re.sub(r"^Value error, ", "", detail["msg"])
            found.append(
                Problem(
                    location=".".join(str(p) for p in detail["loc"]),
                    where=_where(detail["loc"]),
                    message=message,
                )
            )
        return found
    return [Problem(location="", where="file", message=str(error))]


def _describe(model: Any) -> Transaction:
    st = model.header.st_segment
    claims = sum(1 for _ in model.claims()) if hasattr(model, "claims") else None
    return Transaction(
        transaction_set=st.transaction_set_identifier_code,
        control_number=st.transaction_set_control_number,
        implementation=getattr(st, "implementation_convention_reference", None),
        claims=claims,
    )


# what the system answers when there is nothing at a path, or when the string
# cannot be a path on this system, as X12 text often cannot
_NO_SUCH_PATH = {errno.ENOENT, errno.ENOTDIR, errno.ENAMETOOLONG, errno.EINVAL}


def _look_up(source: str) -> Tuple[bool, Optional[str]]:
    """
    Whether ``source`` names something on this machine, and the reason when
    the system refuses to reach, open or read it.
    """
    # never for a source that cannot be a path: expanding a null byte may raise
    if len(source) > 4096 or "\0" in source:
        return False, None
    path = _path_as_read(source)
    try:
        mode = os.stat(path).st_mode
        # only regular files: opening a FIFO or a device could block forever
        if not stat.S_ISREG(mode):
            return True, None
    except ValueError:  # characters no path can hold
        return False, None
    except OSError as error:
        if error.errno in _NO_SUCH_PATH:
            return False, None
        return True, error.strerror or type(error).__name__
    try:
        with open(path, "rb") as handle:
            handle.read(1)
    except OSError as error:
        return True, error.strerror or type(error).__name__
    return True, None


def check(source: str, *, allow_paths: bool = True) -> CheckResult:
    """
    Checks X12 text, or the file at a path.

    :param allow_paths: Treat ``source`` as a file path when it names one. Pass
        ``False`` for input from someone else: it is then only read as X12
        text, and the result never says whether a path exists.
    :return: whether it is valid, the transactions found, and the problems.
    """
    text = source.lstrip()
    if not allow_paths and not is_x12_data(text):
        return CheckResult(
            valid=False,
            problems=[
                Problem("", "file", "not X12 text: X12 begins with an ISA segment")
            ],
        )
    if not is_x12_data(text) and not is_x12_file(source):
        exists, reason = _look_up(source)
        # a "~" that does not begin a path is taken for a segment terminator
        is_text = "\n" in source or ("~" in source and not source.startswith("~/"))
        if reason:
            message = f"cannot be opened or read: {reason}"
        elif exists or is_text:
            message = "not an X12 file: X12 begins with an ISA segment"
        else:
            message = "file not found"
        return CheckResult(valid=False, problems=[Problem("", "file", message)])
    try:
        with X12ModelReader(
            text if is_x12_data(text) else source, allow_paths=allow_paths
        ) as reader:
            models = list(reader.models())
    except IndexError:
        return CheckResult(
            valid=False,
            problems=[
                Problem(
                    "",
                    "ISA segment",
                    "the interchange envelope is incomplete or malformed, so the "
                    "file cannot be read as X12",
                )
            ],
        )
    except READ_ERRORS as error:
        return CheckResult(valid=False, problems=problems(error))
    except OSError as error:
        reason = error.strerror or type(error).__name__
        return CheckResult(
            valid=False,
            problems=[Problem("", "file", f"cannot be opened or read: {reason}")],
        )
    if not models:
        return CheckResult(
            valid=False,
            problems=[Problem("", "file", "no transactions found")],
        )
    return CheckResult(valid=True, transactions=[_describe(m) for m in models])


def _check_stdin() -> CheckResult:
    """Checks the X12 text on standard input."""
    try:
        text = _read_x12_from_stdin()
    except (ValueError, OSError) as error:
        return CheckResult(valid=False, problems=problems(error))
    return check(text, allow_paths=False)


def _summary(result: CheckResult) -> str:
    sets = ", ".join(
        f"{t.transaction_set}, {t.implementation}"
        if t.implementation
        else t.transaction_set
        for t in result.transactions
    )
    count = len(result.transactions)
    text = f"{count} transaction{'s' if count != 1 else ''} ({sets})"
    claims = [t.claims for t in result.transactions if t.claims is not None]
    if claims:
        total = sum(claims)
        text += f", {total} claim{'s' if total != 1 else ''}"
    return text


def _print(line: str) -> None:
    """Prints a line, with what standard output cannot encode shown escaped."""
    while True:
        try:
            print(line)
            return
        except UnicodeEncodeError as error:  # a text stream has written nothing
            # by value: the stream may have changed line ends, and so positions
            refused = error.object[error.start : error.end]
            escaped = refused.encode("ascii", "backslashreplace").decode("ascii")
            if escaped == refused or refused not in line:  # nothing to escape
                raise
            line = line.replace(refused, escaped)


def main(argv: Optional[List[str]] = None) -> int:
    """
    The ``x12sdk-validate`` entry point.

    :return: 0 when every file is valid, 1 when any is not.
    """
    parser = argparse.ArgumentParser(
        prog="x12sdk-validate",
        description=(
            "Checks X12 files against the implementation guide rules x12sdk "
            "models and says where any problem is. Reads locally; nothing is "
            "uploaded. Exits 1 if any file is invalid."
        ),
    )
    parser.add_argument(
        "files",
        nargs="+",
        metavar="FILE",
        help="path to an X12 file, or - to read standard input",
    )
    parser.add_argument(
        "--json", action="store_true", help="print one JSON object per file"
    )
    args = parser.parse_args(argv)
    if args.files.count("-") > 1:
        parser.error("standard input (-) can be given only once")

    all_valid = True
    for path in args.files:
        from_stdin = path == "-"
        result = _check_stdin() if from_stdin else check(path)
        name = "standard input" if from_stdin else path
        all_valid = all_valid and result.valid
        if args.json:
            _print(json.dumps({"file": path, **asdict(result)}))
        elif result.valid:
            _print(f"{name}: valid — {_summary(result)}")
        else:
            _print(f"{name}: INVALID")
            for problem in result.problems:
                _print(f"  {problem.where}: {problem.message}")
    return 0 if all_valid else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
