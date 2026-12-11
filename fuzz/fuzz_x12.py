"""
Coverage-guided fuzz target for x12sdk (Atheris, run by ClusterFuzzLite).

Each input is read as X12 text and passed through the readers, check() and
the 999 and TA1 builders. A crash is any of:

- an exception other than the documented ValueError (pydantic's
  ValidationError is one) or X12ParseException;
- check() raising at all;
- a transaction set that reads but holds fewer segments than it was given
  (data lost without an error);
- a 999 reply that does not read back as a valid 999.

TestOneInput is plain Python, so the seed corpus is also replayed in the
normal test suite (src/tests/test_fuzz_target.py) without Atheris.
"""

import sys

from x12sdk.acknowledge import acknowledge_999, acknowledge_ta1
from x12sdk.io import X12ModelReader
from x12sdk.parsing import X12ParseException
from x12sdk.validation import check

CONTROL = ("ISA", "GS", "GE", "IEA")
DOCUMENTED = (ValueError, X12ParseException)


def _read(text: str):
    with X12ModelReader(text, allow_paths=False) as reader:
        return list(reader.models())


def _segment_count(models) -> int:
    return sum(
        len([s for s in m.x12().replace("\n", "").split("~") if s]) for m in models
    )


def _given(text: str) -> int:
    """Segments between the envelopes, split as the reader splits them."""
    separator, terminator = text[3], text[105]
    body = text
    for line_break in ("\r", "\n"):
        if line_break != terminator:
            body = body.replace(line_break, "")
    names = [s.split(separator)[0].strip() for s in body.split(terminator)]
    return sum(1 for name in names if name and name not in CONTROL)


def TestOneInput(data: bytes) -> None:
    text = data.decode("utf-8", errors="replace")

    check(text, allow_paths=False)  # must never raise

    try:
        models = _read(text)
    except DOCUMENTED:
        models = None
    if models:
        given = _given(text)
        written = _segment_count(models)
        if written != given:
            raise AssertionError(f"read {given} segments but the models hold {written}")

    try:
        reply = acknowledge_999(text, allow_paths=False)
    except DOCUMENTED:
        reply = None
    if reply is not None:
        _read(reply)  # the reply must itself be a valid 999

    try:
        acknowledge_ta1(text, allow_paths=False)
    except DOCUMENTED:
        pass


def main() -> None:  # pragma: no cover - runs under Atheris only
    import atheris

    atheris.instrument_all()
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":  # pragma: no cover
    main()
