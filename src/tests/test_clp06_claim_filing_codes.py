"""
test_clp06_claim_filing_codes.py

CLP06, the claim filing indicator, in the 835 (5010) and in the 4010 CLP
segment model.

What is pinned: the 837 SBR09 field of this library already accepts the
values 11, BL, CI and FI, so CLP06 must accept them too, and write each back
unchanged. They are not members of the CLP06 enum: they are accepted the way
any well-formed value outside the enum (`ZY`) is, as the 271 EB03 field does
for an unknown well-formed service type code. The enum is a list of values the
library knows by name, not a gate, and its values are pinned here exactly.
Every listed value stays accepted. A malformed value (empty, or longer than the
two characters the element allows) is still rejected.

Every input is built inline from invented values.
"""

import pytest
from pydantic import ValidationError

from x12sdk.v4010.segments import ClpSegment as ClpSegment4010
from x12sdk.v5010.segments import ClpSegment as ClpSegment5010

from .healthcare_claim_payment.hard_835_support import (
    claim,
    parse,
    remittance,
    segment,
)

UNLISTED_837_VALUES = ["11", "BL", "CI", "FI"]
# The values of the CLP06 enum, in sorted order.
LISTED_VALUES = [
    "12",
    "13",
    "14",
    "15",
    "16",
    "17",
    "AM",
    "CH",
    "DS",
    "HM",
    "LM",
    "MA",
    "MB",
    "MC",
    "OF",
    "TV",
    "VA",
    "WC",
    "ZZ",
]
UNLISTED_WELL_FORMED = "ZY"
MALFORMED_VALUES = ["", "ABC", "123"]

SEGMENT_MODELS = [
    pytest.param(ClpSegment5010, id="5010"),
    pytest.param(ClpSegment4010, id="4010"),
]


def clp_segment_data(filing: str) -> dict:
    return {
        "patient_control_number": "PCN1",
        "claim_status_code": "1",
        "total_claim_charge_amount": "100.00",
        "claim_payment_amount": "100.00",
        "claim_filing_indicator_code": filing,
    }


def remittance_with(filing: str) -> str:
    """An 835 whose only claim carries `filing` in CLP06."""
    segments = claim("100.00", "100.00")
    segments[0] = f"CLP*DOEJANE1*1*100.00*100.00**{filing}*PCN1"
    return remittance("100.00", [segments])


def written_clp06(text: str) -> str:
    return segment(parse(text).x12(use_new_lines=False), "CLP")[6]


# --- the 835 transaction (5010) ----------------------------------------------


@pytest.mark.parametrize("filing", UNLISTED_837_VALUES)
def test_835_clp06_accepts_a_value_the_837_accepts_and_writes_it_back(filing):
    text = remittance_with(filing)
    assert written_clp06(text) == filing


@pytest.mark.parametrize("filing", LISTED_VALUES)
def test_835_clp06_accepts_every_listed_value(filing):
    assert written_clp06(remittance_with(filing)) == filing


def test_835_clp06_accepts_an_unlisted_well_formed_value_like_eb03():
    """
    The 271 EB03 field accepts a well-formed code that is in no list and
    writes it back unchanged; CLP06 does the same.
    """
    assert written_clp06(remittance_with(UNLISTED_WELL_FORMED)) == (
        UNLISTED_WELL_FORMED
    )


@pytest.mark.parametrize("filing", MALFORMED_VALUES)
def test_835_clp06_rejects_a_malformed_value(filing):
    with pytest.raises(ValidationError):
        parse(remittance_with(filing))


# --- the segment model, 5010 and 4010 ----------------------------------------


def expected_x12(filing: str) -> str:
    return f"CLP*PCN1*1*100.00*100.00**{filing}~"


@pytest.mark.parametrize("model", SEGMENT_MODELS)
def test_clp06_enum_holds_exactly_the_listed_values(model):
    values = sorted(member.value for member in model.ClaimFilingIndicatorCode)
    assert values == LISTED_VALUES


@pytest.mark.parametrize("model", SEGMENT_MODELS)
@pytest.mark.parametrize("filing", UNLISTED_837_VALUES)
def test_clp_segment_accepts_a_value_the_837_accepts(model, filing):
    assert model(**clp_segment_data(filing)).x12() == expected_x12(filing)


@pytest.mark.parametrize("model", SEGMENT_MODELS)
@pytest.mark.parametrize("filing", LISTED_VALUES)
def test_clp_segment_accepts_every_listed_value(model, filing):
    assert model(**clp_segment_data(filing)).x12() == expected_x12(filing)


@pytest.mark.parametrize("model", SEGMENT_MODELS)
def test_clp_segment_accepts_an_unlisted_well_formed_value_like_eb03(model):
    filing = UNLISTED_WELL_FORMED
    assert model(**clp_segment_data(filing)).x12() == expected_x12(filing)


@pytest.mark.parametrize("model", SEGMENT_MODELS)
@pytest.mark.parametrize("filing", MALFORMED_VALUES)
def test_clp_segment_rejects_a_malformed_value(model, filing):
    with pytest.raises(ValidationError):
        model(**clp_segment_data(filing))
