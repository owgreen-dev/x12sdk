"""
test_lx_ascii_digits.py

LX01 (assigned number) is an N0 element: ASCII digits only. Python's \\d also
matches Arabic-Indic, full-width and other decimal digits, so the field must
not be checked with it.
"""

import pytest
from pydantic import ValidationError

from x12sdk.generate import generate_835
from x12sdk.io import X12ModelReader
from x12sdk.v4010.segments import LxSegment as LxSegment4010
from x12sdk.v5010.segments import LxSegment as LxSegment5010

LX_SEGMENTS = [LxSegment5010, LxSegment4010]
IDS = ["v5010", "v4010"]

NON_ASCII = [
    "١٢٣",  # Arabic-Indic 123
    "١",  # a single Arabic-Indic digit
    "１２３",  # full-width 123
    "１",  # a single full-width digit
    "1٢３",  # ASCII, Arabic-Indic and full-width mixed
    "12٣",  # ASCII followed by one non-ASCII digit
]


@pytest.mark.parametrize("segment", LX_SEGMENTS, ids=IDS)
@pytest.mark.parametrize("value", NON_ASCII)
def test_lx01_rejects_non_ascii_digits(segment, value):
    with pytest.raises(ValidationError):
        segment(assigned_number=value)


@pytest.mark.parametrize("segment", LX_SEGMENTS, ids=IDS)
@pytest.mark.parametrize("value", ["1", "01", "123456", "999999"])
def test_lx01_accepts_ascii_digits(segment, value):
    assert segment(assigned_number=value).assigned_number == value


@pytest.mark.parametrize("segment", LX_SEGMENTS, ids=IDS)
@pytest.mark.parametrize("value", ["", "0000001", "12a", "-1", "1.5", " 1", "1\n"])
def test_lx01_still_rejects_other_malformed_values(segment, value):
    with pytest.raises(ValidationError):
        segment(assigned_number=value)


@pytest.mark.parametrize("digits", ["12a", "١", "１"])
def test_a_transaction_with_a_non_ascii_lx01_is_rejected(digits):
    text = generate_835(seed=1, claims=1)
    assert text.count("LX*1~") == 1
    text = text.replace("LX*1~", f"LX*{digits}~", 1)
    with pytest.raises(ValidationError):
        with X12ModelReader(text) as reader:
            list(reader.models())


def test_the_unchanged_transaction_still_parses():
    with X12ModelReader(generate_835(seed=1, claims=1)) as reader:
        assert len(list(reader.models())) == 1
