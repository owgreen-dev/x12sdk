"""
Two code list follow-ups.

1. The 5010 HCP segment accepts pricing methodology (HCP01) 06, as the 4010 HCP segment and the 837I claim level
   HCP segment already do. Its other code lists stay as they are.
2. The 4010 EB segment treats its repeating service type code the way the 5010 EB segment does: any value of one
   or two characters per repetition, an empty repetition is kept, and a list holding only empty values is refused.

Tests named `test_control_...` pass before and after the change. Every input is built inline from invented values.
"""

import pytest
from pydantic import ValidationError

from tests.hard_b_support import assert_round_trip, interchange, parse_one
from x12sdk.v4010.segments import EbSegment as EbSegment4010
from x12sdk.v4010.segments import HcpSegment as HcpSegment4010
from x12sdk.v5010.segments import HcpSegment
from x12sdk.v5010.x12_837_005010X223A3.segments import Loop2300HcpSegment


def error_locations(error: ValidationError) -> list:
    return [detail["loc"] for detail in error.errors()]


# 1. HCP01 06


def hcp(segment_class=HcpSegment, **values):
    data = {"pricing_methodology": "06", "repriced_allowed_amount": "100.00"}
    data.update(values)
    return segment_class(**data)


def test_hcp_accepts_pricing_methodology_06():
    segment = hcp()
    assert segment.pricing_methodology == "06"
    assert segment.x12() == "HCP*06*100.00~"


@pytest.mark.parametrize("segment_class", [HcpSegment4010, Loop2300HcpSegment])
def test_control_other_hcp_segments_accept_06(segment_class):
    assert hcp(segment_class).x12() == "HCP*06*100.00~"


@pytest.mark.parametrize(
    "code",
    "00 01 02 03 04 05 07 08 09 10 11 12 13 14".split(),
)
def test_control_hcp_accepts_the_listed_pricing_methodologies(code):
    assert hcp(pricing_methodology=code).pricing_methodology == code


@pytest.mark.parametrize("code", ["15", "99", "6", "060", "ZZ", "", None])
def test_control_hcp_still_refuses_other_pricing_methodologies(code):
    with pytest.raises(ValidationError) as caught:
        hcp(pricing_methodology=code)
    assert ("pricing_methodology",) in error_locations(caught.value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("reject_reason_code", "T7"),
        ("policy_compliance_code", "6"),
        ("exception_code", "7"),
    ],
)
def test_control_hcp_other_code_lists_stay_strict(field, value):
    with pytest.raises(ValidationError) as caught:
        hcp(pricing_methodology="03", **{field: value})
    assert error_locations(caught.value) == [(field,)]


# Whole transactions. Each entry is (version, header, body up to the claim level HCP position, the service line).

SUBMITTER = [
    "NM1*41*2*EXAMPLE SUBMITTER*****46*SUB001",
    "PER*IC*JANE DOE*TE*5555550100",
    "NM1*40*2*EXAMPLE RECEIVER*****46*REC001",
    "HL*1**20*1",
]
PARTIES = [
    "NM1*85*2*EXAMPLE CLINIC*****XX*1234567893",
    "N3*1 MAIN ST",
    "N4*SPRINGFIELD*IL*62701",
    "REF*EI*123456789",
    "HL*2*1*22*0",
    "SBR*P*18*GRP001******CI",
    "NM1*IL*1*DOE*JANE****MI*MEMBER001",
    "N3*2 ELM ST",
    "N4*SPRINGFIELD*IL*62702",
    "DMG*D8*19800101*F",
    "NM1*PR*2*EXAMPLE PAYER*****PI*99999",
]

CLAIMS = {
    "837P": (
        "005010X222A2",
        SUBMITTER + PARTIES + ["CLM*CLAIM0001*40.00***11:B:1*Y*A*Y*Y", "HI*ABK:71516"],
        ["LX*1", "SV1*HC:99213*40.00*UN*1.00***1", "DTP*472*D8*20260101"],
    ),
    "837I": (
        "005010X223A3",
        SUBMITTER
        + ["PRV*BI*PXC*203BA0200N"]
        + PARTIES
        + [
            "CLM*CLAIM0001*89.93***14:A:1*Y*A*Y*Y",
            "DTP*434*D8*20260101",
            "CL1*3**01",
            "HI*BK:3669",
        ],
        ["LX*1", "SV2*0305*HC:85025*89.93*UN*1.00", "DTP*472*D8*20260101"],
    ),
    "837D": (
        "005010X224A2",
        SUBMITTER
        + ["PRV*BI*PXC*1223G0001X"]
        + PARTIES
        + ["CLM*CLAIM0001*200.00***11:B:1*Y*A*Y*Y"],
        ["LX*1", "SV3*AD:D0330*200.00****1", "DTP*472*D8*20260101"],
    ),
}


def claim(kind: str, level: str, code: str):
    """A claim holding one HCP segment with the given HCP01, at the claim or the service line level."""
    version, claim_level, line = CLAIMS[kind]
    segment = f"HCP*{code}*30.00*10.00"
    body = list(claim_level)
    if level == "claim":
        body += [segment] + line
    else:
        body += line + [segment]
    header = [f"ST*837*0001*{version}", "BHT*0019*00*REF0001*20260101*1030*CH"]
    return interchange("HC", version, header, body)


def hcp_of(model, level: str):
    patient_level = model.loop_2000a[0].loop_2000b[0]
    loop_2300 = patient_level.loop_2300[0]
    if level == "claim":
        return loop_2300.hcp_segment
    return loop_2300.loop_2400[0].hcp_segment


LEVELS = [(kind, level) for kind in CLAIMS for level in ("claim", "line")]


@pytest.mark.parametrize("kind,level", LEVELS)
def test_control_transaction_with_hcp_03_round_trips(kind, level):
    text, segments = claim(kind, level, "03")
    assert_round_trip(text, segments)
    assert hcp_of(parse_one(text), level).pricing_methodology == "03"


# The 837I claim level already accepts 06; it is here so that all six positions are covered.
@pytest.mark.parametrize("kind,level", LEVELS)
def test_transaction_with_hcp_06_round_trips(kind, level):
    text, segments = claim(kind, level, "06")
    assert_round_trip(text, segments)
    assert hcp_of(parse_one(text), level).pricing_methodology == "06"


@pytest.mark.parametrize("kind,level", LEVELS)
def test_control_transaction_with_an_unlisted_pricing_methodology_is_refused(
    kind, level
):
    text, _ = claim(kind, level, "15")
    with pytest.raises(ValidationError):
        parse_one(text)


# 2. EB03 (4010). The library has no 4010 eligibility transaction, so these are segment level.


def eb(service_type_code):
    return EbSegment4010(
        eligibility_benefit_information="1", service_type_code=service_type_code
    )


def test_control_eb_4010_nested_enum_keeps_its_name_and_members():
    codes = EbSegment4010.ServiceTypeCode
    assert codes.__name__ == "ServiceTypeCode"
    assert (len(codes.__members__), len(codes)) == (185, 183)
    assert codes.MEDICAL_CARE.value == "1"
    assert codes.REHABILITATION_ROOM_AND_BOARD.value == "AA"
    assert codes.PROFESSIONAL_PHYSICIAN_VISIT_OUTPATIENT.value == "99"


@pytest.mark.parametrize(
    "values", [["1"], ["30"], ["AA"], ["1", "33", "UC"], ["99", "A9"]]
)
def test_control_eb_4010_listed_codes(values):
    listed = {member.value for member in EbSegment4010.ServiceTypeCode}
    assert set(values) <= listed
    segment = eb(values)
    assert segment.service_type_code == values
    assert segment.x12() == f"EB*1**{'^'.join(values)}~"


@pytest.mark.parametrize(
    "values",
    [
        ["ZZ"],
        ["Q"],
        ["9Z"],
        ["30", "ZZ", "Q"],
        ["ZZ", "30"],
        [f"{number:02d}" for number in range(1, 100)],
    ],
    ids=["ZZ", "Q", "9Z", "mixed", "unlisted_first", "ninety_nine"],
)
def test_eb_4010_accepts_any_one_or_two_character_code(values):
    segment = eb(values)
    assert segment.service_type_code == values
    assert segment.x12() == f"EB*1**{'^'.join(values)}~"


@pytest.mark.parametrize(
    "values",
    [["30", ""], ["2", "", "30"], ["", "30"], ["30", "", "", "33"], ["ZZ", "", "1"]],
    ids=["end", "middle", "start", "middle_two", "unlisted"],
)
def test_eb_4010_keeps_an_empty_repetition(values):
    segment = eb(values)
    assert segment.service_type_code == values
    assert segment.x12() == f"EB*1**{'^'.join(values)}~"


def test_control_eb_4010_service_type_code_is_optional():
    assert eb(None).service_type_code is None


@pytest.mark.parametrize(
    "values",
    [
        ["123"],
        ["UCMB"],
        ["30X"],
        ["123", "30"],
        ["30", "123", "33"],
        ["30", "", "UCMB"],
        [""],
        ["", ""],
        "30",
    ],
)
def test_control_eb_4010_still_refuses_long_and_entirely_empty_values(values):
    with pytest.raises(ValidationError) as caught:
        eb(values)
    assert any(loc[0] == "service_type_code" for loc in error_locations(caught.value))
