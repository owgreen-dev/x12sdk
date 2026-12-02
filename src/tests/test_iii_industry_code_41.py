"""
III02 in the 270 and 271 005010X279A1 eligibility transactions (loop 2110C
and, in the 270, 2110D).

Pinned here:
- the value "41" is accepted in III02 and written back unchanged, in the 270
  and in the 271;
- the values 21, 31, 42 and 99 stay accepted (controls);
- in the III02 enum of both transactions, AMBULANCE_LAND is "41" and
  SKILLED_NURSING_FACILITY is "31", each a member of its own;
- the enum has no member named AMBULANCE_LAND_41;
- SKILLED_NURSING_FACILITY and AMBULANCE_LAND are the only names for "31"
  and "41", and neither is an alias;
- a malformed value is rejected (control): empty or three characters in the
  270; empty only in the 271, whose loops use the shared IiiSegment with a
  free-string III02 (the 271 enum class is not used by its loops).

Every input is built inline from invented values.
"""

import pytest
from pydantic import ValidationError

from x12sdk.io import X12ModelReader
from x12sdk.v5010.x12_270_005010X279A1.segments import (
    Loop2110IiiSegment as Iii270,
)
from x12sdk.v5010.x12_271_005010X279A1.segments import (
    Loop2110IiiSegment as Iii271,
)

ISA = "ISA*00*          *00*          *ZZ*SENDERID       *ZZ*RECEIVERID     *260101*1200*^*00501*000000001*0*T*:~"
PAYER = "NM1*PR*2*EXAMPLE PAYER*****PI*99999"
RECEIVER = "NM1*1P*2*EXAMPLE CLINIC*****XX*1234567893"
SUBSCRIBER = "NM1*IL*1*DOE*JANE****MI*MEMBER001"

ACCEPTED_CONTROLS = ["21", "31", "42", "99"]


def wrap(st: list, functional_id: str, version: str) -> str:
    st = list(st)
    st.append(f"SE*{len(st) + 1}*0001")
    segments = [f"GS*{functional_id}*SENDER*RECEIVER*20260101*1200*1*X*{version}"]
    segments += st + ["GE*1*1", "IEA*1*000000001"]
    return ISA + "".join(s + "~" for s in segments)


def build_270(iii: str, dependent: bool = False) -> str:
    st = [
        "ST*270*0001*005010X279A1",
        "BHT*0022*13*10001*20260101*1200",
        "HL*1**20*1",
        PAYER,
        "HL*2*1*21*1",
        RECEIVER,
    ]
    if dependent:
        st += [
            "HL*3*2*22*1",
            SUBSCRIBER,
            "HL*4*3*23*0",
            "NM1*03*1*DOE*JUNIOR",
            "EQ*30",
            iii,
        ]
    else:
        st += ["HL*3*2*22*0", SUBSCRIBER, "EQ*30", iii]
    return wrap(st, "HS", "005010X279A1")


def build_271(iii: str) -> str:
    st = [
        "ST*271*0001*005010X279A1",
        "BHT*0022*11*10001*20260101*1200",
        "HL*1**20*1",
        PAYER,
        "HL*2*1*21*1",
        RECEIVER,
        "HL*3*2*22*0",
        SUBSCRIBER,
        "EB*1**30",
        iii,
    ]
    return wrap(st, "HB", "005010X279A1")


def parse(text: str) -> list:
    with X12ModelReader(text) as reader:
        return list(reader.models())


def st_to_se(text: str) -> list:
    segments = [s for s in text.replace("\n", "").split("~") if s]
    start = next(i for i, s in enumerate(segments) if s.startswith("ST*"))
    end = next(i for i, s in enumerate(segments) if s.startswith("SE*"))
    return segments[start : end + 1]


def assert_round_trip(text: str) -> None:
    models = parse(text)
    assert len(models) == 1
    assert st_to_se(models[0].x12(use_new_lines=False)) == st_to_se(text)


def assert_rejected_on_iii(text: str) -> None:
    with pytest.raises(ValidationError) as caught:
        parse(text)
    locations = [tuple(str(p) for p in e["loc"]) for e in caught.value.errors()]
    assert any("industry_code" in loc for loc in locations), locations


@pytest.mark.parametrize("code", ["41"] + ACCEPTED_CONTROLS)
def test_270_subscriber_iii02_round_trips(code):
    assert_round_trip(build_270(f"III*ZZ*{code}"))


@pytest.mark.parametrize("code", ["41"] + ACCEPTED_CONTROLS)
def test_270_dependent_iii02_round_trips(code):
    assert_round_trip(build_270(f"III*ZZ*{code}", dependent=True))


@pytest.mark.parametrize("code", ["41"] + ACCEPTED_CONTROLS)
def test_271_iii02_round_trips(code):
    assert_round_trip(build_271(f"III*ZZ*{code}"))


BOTH_CLASSES = pytest.mark.parametrize(
    "iii_class", [Iii270, Iii271], ids=["270", "271"]
)


@BOTH_CLASSES
def test_ambulance_land_is_41(iii_class):
    codes = iii_class.IndustryCode
    assert codes.AMBULANCE_LAND.value == "41"
    assert codes["AMBULANCE_LAND"] is codes("41")
    assert codes("41").name == "AMBULANCE_LAND"


@BOTH_CLASSES
def test_skilled_nursing_facility_stays_31(iii_class):
    codes = iii_class.IndustryCode
    assert codes.SKILLED_NURSING_FACILITY.value == "31"
    assert codes["SKILLED_NURSING_FACILITY"] is codes("31")
    assert codes("31").name == "SKILLED_NURSING_FACILITY"


@BOTH_CLASSES
def test_no_member_named_ambulance_land_41(iii_class):
    assert "AMBULANCE_LAND_41" not in iii_class.IndustryCode.__members__


@BOTH_CLASSES
def test_names_for_31_and_41_are_not_aliases(iii_class):
    # __members__ includes alias names; an alias reports its target's name.
    names = {
        name: (member.name, member.value)
        for name, member in iii_class.IndustryCode.__members__.items()
        if member.value in ("31", "41")
    }
    assert names == {
        "SKILLED_NURSING_FACILITY": ("SKILLED_NURSING_FACILITY", "31"),
        "AMBULANCE_LAND": ("AMBULANCE_LAND", "41"),
    }


@pytest.mark.parametrize("value", ["", "411"])
def test_270_malformed_iii02_rejected(value):
    assert_rejected_on_iii(build_270(f"III*ZZ*{value}"))


def test_271_empty_iii02_rejected():
    # The 271 loops use the shared IiiSegment, where III02 is a free string, so
    # only an empty value (qualifier without a value) is malformed there today.
    with pytest.raises(ValidationError):
        parse(build_271("III*ZZ*"))
