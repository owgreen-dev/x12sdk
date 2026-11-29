"""
The CUR segment carries a three-character currency code that is not limited to
USD: any three-character value is accepted and written back unchanged, and a
value of any other length is rejected. The 835 header sample
``foreign-currency.835`` carries one, so the round-trip sweep exercises it.
"""

import os

import pytest
from pydantic import ValidationError

from x12sdk.io import X12ModelReader
from x12sdk.v5010.segments import CurSegment

from .support import resources_directory


@pytest.mark.parametrize("code", ["USD", "GBP", "EUR", "JPY", "XXX"])
def test_cur_accepts_a_three_character_code_and_writes_it_back(code):
    segment = CurSegment(entity_identifier_code="85", currency_code=code)
    assert segment.x12() == f"CUR*85*{code}~"


@pytest.mark.parametrize("code", ["", "US", "USDX"])
def test_cur_rejects_a_code_of_another_length(code):
    with pytest.raises(ValidationError, match="at (least|most) 3 characters"):
        CurSegment(entity_identifier_code="85", currency_code=code)


def test_835_header_keeps_a_non_usd_currency_code():
    path = os.path.join(resources_directory, "835_005010X221A1", "foreign-currency.835")
    with X12ModelReader(path) as reader:
        models = list(reader.models())
    assert len(models) == 1
    cur = models[0].header.cur_segment
    assert cur.entity_identifier_code == "PR"
    assert cur.currency_code == "GBP"
    assert cur.x12() == "CUR*PR*GBP~"
