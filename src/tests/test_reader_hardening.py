"""
Reading files as they arrive from trading partners.

Pinned here:
- CRLF and LF line breaks between segments are ignored, and a newline used
  as the segment terminator still separates segments;
- an ISA shorter than its fixed 106 characters is a ValueError naming the
  ISA, not an IndexError;
- an unsupported transaction set, version or segment is an
  X12UnsupportedException, which is both an X12ParseException and (as
  before 3.3.0) a KeyError, and its message is a plain sentence;
- dates must be real CCYYMMDD (or CCYYMMDDHHMM) values in ASCII digits: a
  bad date is an error, never read as empty, and a date range must be two
  dates with the start on or before the end;
- none of these messages quotes the value.

Every input is generated or built inline from invented values.
"""

import pytest

from x12sdk.generate import generate_835, generate_837p
from x12sdk.io import X12ModelReader
from x12sdk.parsing import X12ParseException, X12UnsupportedException
from x12sdk.validation import check


def read_all(x12: str) -> list:
    with X12ModelReader(x12, allow_paths=False) as reader:
        return list(reader.models())


@pytest.mark.parametrize("line_break", ["\r\n", "\n", "\r", ""])
def test_line_breaks_between_segments_are_ignored(line_break):
    x12 = generate_835(seed=1, claims=2).replace("~\n", "~" + line_break)
    assert len(read_all(x12)) == 1
    assert check(x12, allow_paths=False).valid


def test_newline_as_the_segment_terminator():
    x12 = generate_835(seed=1, claims=2)
    isa_terminator = 105
    assert x12[isa_terminator] == "~"
    newline_terminated = x12.replace("~\n", "\n").rstrip("~") + "\n"
    assert newline_terminated[isa_terminator] == "\n"
    models = read_all(newline_terminated)
    assert len(models) == 1
    assert models[0].x12() == read_all(x12)[0].x12()


def test_crlf_with_a_newline_terminator():
    x12 = generate_835(seed=1, claims=1).replace("~\n", "\r\n").rstrip("~") + "\r\n"
    assert len(read_all(x12)) == 1


def test_short_isa_is_explained():
    with pytest.raises(ValueError, match="ISA segment is incomplete"):
        read_all("ISA*00*")


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("ST*835*", "ST*999*", "Transaction set 999 .* is not supported"),
        ("ST*835*", "ST*ABC*", "not a transaction set identifier code"),
        ("BPR*", "ZZZ*", "Unsupported segment ZZZ"),
    ],
)
def test_unsupported_input_is_a_parse_error_and_a_key_error(old, new, message):
    x12 = generate_835(seed=1, claims=1).replace(old, new, 1)
    with pytest.raises(X12UnsupportedException, match=message) as caught:
        read_all(x12)
    assert isinstance(caught.value, X12ParseException)
    assert isinstance(caught.value, KeyError)
    # a sentence, not a quoted key
    assert not str(caught.value).startswith("'")


def with_date(segment_prefix: str, value: str) -> str:
    """An 837P whose first segment starting with segment_prefix gets the date value."""
    segments = generate_837p(seed=2, claims=1).split("~\n")
    for i, segment in enumerate(segments):
        if segment.startswith(segment_prefix):
            elements = segment.split("*")
            elements[-1] = value
            segments[i] = "*".join(elements)
            return "~\n".join(segments)
    raise AssertionError(segment_prefix)


@pytest.mark.parametrize(
    "prefix, value",
    [
        ("DMG*D8*", "19841399"),  # impossible date of birth
        ("DMG*D8*", "1984"),  # too short: was read as empty
        ("DMG*D8*", "ABCDEFGH"),
        ("DMG*D8*", "١٩٨٤٠٥٠١"),  # Arabic-Indic digits
        ("DTP*472*D8*", "2026"),
    ],
)
def test_bad_dates_are_errors(prefix, value):
    result = check(with_date(prefix, value), allow_paths=False)
    assert not result.valid
    assert all(value not in p.message for p in result.problems)


@pytest.mark.parametrize(
    "value",
    [
        "-",
        "1-2",
        "20260101-20250101",  # end before start
        "20260101-20260102-20260103",
        "19840229-SECRETDOB",
        "20261301-20261302",
    ],
)
def test_bad_date_ranges_are_errors(value):
    x12 = with_date("DTP*472*D8*", value).replace(
        f"DTP*472*D8*{value}", f"DTP*472*RD8*{value}"
    )
    result = check(x12, allow_paths=False)
    assert not result.valid
    if len(value) > 1:  # a lone dash is in any sentence
        assert all(value not in p.message for p in result.problems)


def test_good_date_range_is_read():
    x12 = with_date("DTP*472*D8*", "20260101-20260105").replace(
        "DTP*472*D8*20260101-20260105", "DTP*472*RD8*20260101-20260105"
    )
    assert check(x12, allow_paths=False).valid
