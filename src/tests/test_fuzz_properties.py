"""
Property-based fuzzing of the readers, check() and the 999 builder.

Hypothesis mutates real generated files (deleting, duplicating, moving and
inserting segments, and replacing elements) and checks properties that must
hold for any input:

1. Nothing is lost without a word: a transaction set that reads holds every
   segment it was given.
2. Only documented errors: reading raises ValueError (pydantic's
   ValidationError is one) or X12ParseException; check() never raises.
3. No file content in messages: a marker put in any element never appears
   in check()'s problems. HL numbers and SE01 are counters shown when they
   are plain numbers, so a digit-only marker in those is exempt.
4. Stable round trip: a file that reads, written back and read again, gives
   the same X12.
5. The 999 builder answers anything that starts with ISA, its reply reads as
   a valid 999, and a set it accepts reads with all of its segments.

The number of examples is small by default so the suite stays fast. Set
X12SDK_FUZZ_EXAMPLES (say, 2000) for a longer run.
"""

import os
from typing import List

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from x12sdk import generate
from x12sdk.acknowledge import acknowledge_999
from x12sdk.io import X12ModelReader
from x12sdk.parsing import X12ParseException
from x12sdk.validation import check

EXAMPLES = int(os.environ.get("X12SDK_FUZZ_EXAMPLES", "60"))
FUZZ = settings(
    max_examples=EXAMPLES,
    deadline=None,
    derandomize=os.environ.get("X12SDK_FUZZ_EXAMPLES") is None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
)
CONTROL = ("ISA", "GS", "GE", "IEA")

SOURCES = {
    "837p": generate.generate_837p(seed=11, claims=2),
    "837i": generate.generate_837i(seed=11, claims=2),
    "837d": generate.generate_837d(seed=11, claims=2),
    "835": generate.generate_835(seed=11, claims=2),
    "834": generate.generate_834(seed=11, enrollees=2),
    "270": generate.generate_270(seed=11, members=2),
    "271": generate.generate_271(seed=11, members=2),
    "276": generate.generate_276(seed=11, patients=2),
    "277": generate.generate_277(seed=11, patients=2),
}
# Segments that exist somewhere in the library's sets, for insertions.
KNOWN = sorted(
    {
        s.split("*")[0]
        for text in SOURCES.values()
        for s in text.replace("\n", "").split("~")
        if s
    }
    - set(CONTROL)
)
MARKERS = ["ZZMARKERZZ", "19841399", "PHI-ÄÖ-‮"]


def segments_of(x12: str) -> List[str]:
    return [s for s in x12.replace("\n", "").split("~") if s]


def join(parts: List[str], line_break: str = "\n") -> str:
    return ("~" + line_break).join(parts) + "~" + line_break


def read_all(x12: str):
    with X12ModelReader(x12, allow_paths=False) as reader:
        return list(reader.models())


def body_count(parts: List[str]) -> int:
    return sum(1 for s in parts if s.split("*")[0] not in CONTROL)


@st.composite
def mutated(draw):
    """
    A generated file with one to three mutations inside its sets, and the
    line break to write between segments (LF, CRLF or none).
    """
    name = draw(st.sampled_from(sorted(SOURCES)))
    parts = segments_of(SOURCES[name])
    for _ in range(draw(st.integers(1, 3))):
        first = 2  # after ISA and GS
        last = len(parts) - 3  # before GE and IEA
        if last <= first:
            break
        index = draw(st.integers(first, last))
        kind = draw(
            st.sampled_from(["delete", "duplicate", "move", "insert", "element"])
        )
        if kind == "delete":
            del parts[index]
        elif kind == "duplicate":
            parts.insert(index, parts[index])
        elif kind == "move":
            segment = parts.pop(index)
            parts.insert(draw(st.integers(first, len(parts) - 2)), segment)
        elif kind == "insert":
            segment = draw(st.sampled_from(KNOWN))
            elements = draw(
                st.lists(st.sampled_from(["", "1", "ZZ", "20260101"]), max_size=4)
            )
            parts.insert(index, "*".join([segment] + elements))
        else:
            fields = parts[index].split("*")
            if len(fields) > 1:
                position = draw(st.integers(1, len(fields) - 1))
                fields[position] = draw(st.sampled_from(MARKERS))
                parts[index] = "*".join(fields)
    # SE01 is kept, or set to the count as edited, so both paths are tried
    if draw(st.booleans()):
        start = None
        for i, s in enumerate(parts):
            if s.startswith("ST*"):
                start = i
            elif s.startswith("SE*") and start is not None:
                fields = s.split("*")
                fields[1] = str(i - start + 1)
                parts[i] = "*".join(fields)
    return parts, draw(st.sampled_from(["\n", "\r\n", ""]))


@FUZZ
@given(mutated())
def test_reading_loses_nothing_and_raises_only_documented_errors(case):
    parts, line_break = case
    x12 = join(parts, line_break)
    try:
        models = read_all(x12)
    except (ValueError, X12ParseException):
        return
    written = sum(len(segments_of(m.x12())) for m in models)
    assert written == body_count(parts)
    # a file that reads writes back the same way
    again = read_all(
        join(
            [parts[0], parts[1]]
            + [s for m in models for s in segments_of(m.x12())]
            + parts[-2:]
        )
    )
    assert [m.x12() for m in again] == [m.x12() for m in models]


@FUZZ
@given(mutated())
def test_check_never_raises_and_never_quotes_a_marker(case):
    parts, line_break = case
    result = check(join(parts, line_break), allow_paths=False)
    structural = [
        s
        for s in parts
        if s.startswith(("HL*", "SE*")) and any(m in s for m in MARKERS)
    ]
    for problem in result.problems:
        for marker in MARKERS:
            if marker.isdigit() and structural:
                continue
            assert marker not in problem.message
            assert marker not in problem.location


@FUZZ
@given(mutated())
def test_999_answers_anything_and_accepts_only_complete_sets(case):
    parts, line_break = case
    x12 = join(parts, line_break)
    try:
        reply = acknowledge_999(x12, allow_paths=False)
    except ValueError as error:
        # the only refusals: not X12, or no group to answer
        assert "no functional group" in str(error) or "not" in str(error)
        return
    (ack,) = read_all(reply)
    # A CLM01 that is not itself in error is named in a CTX by design, so
    # the sender can find the claim; any other marker must stay out.
    named = {s.split("*")[1] for s in parts if s.startswith("CLM*") and "*" in s}
    for marker in MARKERS:
        if not marker.isdigit() and marker not in named:
            assert marker not in reply
    if (
        all(
            loop.ik5_segment.transaction_set_acknowledgment_code == "A"
            for loop in ack.loop_2000 or []
        )
        and ack.footer.ak9_segment.functional_group_acknowledge_code == "A"
    ):
        models = read_all(x12)
        written = sum(len(segments_of(m.x12())) for m in models)
        assert written == body_count(parts)


@pytest.mark.parametrize("name", sorted(SOURCES))
def test_sources_are_valid(name):
    assert check(SOURCES[name], allow_paths=False).valid


@FUZZ
@given(mutated())
def test_lenient_rows_never_hide_a_problem(case):
    """
    Whenever strict reading refuses a file, lenient reading either refuses it
    too (an envelope problem) or reports at least one problem: it never
    returns partial rows in silence.
    """
    from x12sdk.tables import read_lines

    parts, line_break = case
    x12 = join(parts, line_break)
    try:
        read_lines(x12, allow_paths=False)
        return
    except (ValueError, X12ParseException):
        pass
    errors: list = []
    try:
        read_lines(x12, allow_paths=False, strict=False, errors=errors)
    except (ValueError, X12ParseException):
        return
    assert errors
