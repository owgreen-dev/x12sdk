"""
The 999 implementation acknowledgment (005010X231A1) and the TA1 segment.

Pinned here:
- the samples read into ImplementationAcknowledgment with the hierarchy
  intact: one 2000 loop per acknowledged set, a 2100 per segment in error, a
  2110 per element in error, and CTX kept with the loop it follows;
- both releases are read: 005010X231A1 and the original 005010X231;
- a 999 with no AK2 loops (an accepted group acknowledged at group level only)
  is read;
- AK904 greater than AK903, and more AK2 loops than AK903, are rejected;
- IK501 and AK901 accept only their codes; the error code elements (IK304,
  IK403, IK502, AK905) accept their listed codes and any other one to three
  characters, so a receiver's unlisted code does not reject the file;
- six-character loop identifiers such as 2010BA are accepted in IK303;
- numbers accept ASCII digits only;
- a 999 written with write_transactions gets GS01 FA;
- the TA1 segment checks its control number, date, time and codes.

Every input is built inline from invented values or is a sample under
resources/999_005010X231A1.
"""

import os

import pytest
from pydantic import ValidationError

from x12sdk.io import X12ModelReader, write_transactions
from x12sdk.v5010.segments import (
    Ak9Segment,
    Ik3Segment,
    Ik4Segment,
    Ik5Segment,
    Ta1Segment,
)
from x12sdk.v5010.x12_999_005010X231A1.transaction_set import (
    ImplementationAcknowledgment,
)

from .support import resources_directory

SAMPLES = os.path.join(resources_directory, "999_005010X231A1")
ISA = "ISA*00*          *00*          *ZZ*PAYERSIM01     *ZZ*SUBMTR01       *261205*0915*^*00501*000000001*0*T*:~"


def wrap(body: list, version: str = "005010X231A1") -> str:
    st = [f"ST*999*0001*{version}"] + list(body)
    st.append(f"SE*{len(st) + 1}*0001")
    segments = [f"GS*FA*PAYERSIM01*SUBMTR01*20261205*0915*1*X*{version}"]
    segments += st + ["GE*1*1", "IEA*1*000000001"]
    return ISA + "".join(s + "~" for s in segments)


def read_one(x12: str) -> ImplementationAcknowledgment:
    with X12ModelReader(x12) as reader:
        models = list(reader.models())
    assert len(models) == 1
    return models[0]


def read_sample(name: str) -> ImplementationAcknowledgment:
    return read_one(os.path.join(SAMPLES, name))


def test_accepted_sample():
    ack = read_sample("accepted.999")
    assert isinstance(ack, ImplementationAcknowledgment)
    assert ack.header.ak1_segment.functional_identifier_code == "HC"
    assert ack.header.ak1_segment.group_control_number == "3051"
    assert [
        loop.ak2_segment.transaction_set_control_number for loop in ack.loop_2000
    ] == [
        "0001",
        "0002",
    ]
    assert all(
        loop.ik5_segment.transaction_set_acknowledgment_code == "A"
        for loop in ack.loop_2000
    )
    assert not any(loop.loop_2100 for loop in ack.loop_2000)
    ak9 = ack.footer.ak9_segment
    assert (
        ak9.functional_group_acknowledge_code,
        ak9.number_of_accepted_transaction_sets,
    ) == ("A", "2")


def test_partially_accepted_sample_keeps_the_hierarchy():
    ack = read_sample("partially-accepted.999")
    accepted, rejected, with_errors = ack.loop_2000
    assert accepted.ik5_segment.transaction_set_acknowledgment_code == "A"

    clm, nm1 = rejected.loop_2100
    assert (
        clm.ik3_segment.segment_id_code,
        clm.ik3_segment.segment_position_in_transaction_set,
    ) == ("CLM", "22")
    assert clm.ik3_segment.loop_identifier_code == "2300"
    assert clm.ctx_segment[0].context_identification == ["CLM01", "PCN-DEMO-0002"]
    assert clm.loop_2110[0].ik4_segment.position_in_segment == ["2"]
    assert clm.loop_2110[0].ik4_segment.data_element_reference_number == "782"
    assert (
        clm.loop_2110[0].ik4_segment.implementation_data_element_syntax_error_code
        == "1"
    )
    assert nm1.ik3_segment.loop_identifier_code == "2010AA"
    assert (
        nm1.loop_2110[0].ik4_segment.implementation_data_element_syntax_error_code
        == "7"
    )
    assert rejected.ik5_segment.transaction_set_acknowledgment_code == "R"
    assert (
        rejected.ik5_segment.implementation_transaction_set_syntax_error_code_1 == "5"
    )

    (ref,) = with_errors.loop_2100
    trigger, business_unit = ref.ctx_segment
    assert trigger.context_identification == ["SITUATIONAL TRIGGER"]
    assert (trigger.segment_id_code, trigger.segment_position_in_transaction_set) == (
        "NM1",
        "30",
    )
    assert trigger.reference_in_segment is None
    assert trigger.position_in_segment == ["8"]
    assert business_unit.context_identification == ["CLM01", "PCN-DEMO-0003"]
    assert with_errors.ik5_segment.transaction_set_acknowledgment_code == "E"
    assert ack.footer.ak9_segment.functional_group_acknowledge_code == "P"


def test_original_release_and_group_error_code():
    ack = read_sample("rejected-group-original-release.999")
    assert ack.header.st_segment.implementation_convention_reference == "005010X231"
    ak9 = ack.footer.ak9_segment
    assert ak9.functional_group_acknowledge_code == "R"
    assert ak9.functional_group_syntax_error_code_1 == "5"
    assert (
        ack.loop_2000[0].ik5_segment.implementation_transaction_set_syntax_error_code_2
        == "5"
    )


def test_group_level_only_acknowledgment():
    ack = read_one(wrap(["AK1*HC*1*005010X222A1", "AK9*A*3*3*3"]))
    assert ack.loop_2000 is None
    assert ack.footer.ak9_segment.number_of_received_transaction_sets == "3"


def test_more_accepted_than_received_is_rejected():
    with pytest.raises(ValidationError, match="AK904"):
        read_one(wrap(["AK1*HC*1*005010X222A1", "AK9*A*1*1*2"]))


def test_more_ak2_loops_than_received_sets_is_rejected():
    body = [
        "AK1*HC*1*005010X222A1",
        "AK2*837*0001*005010X222A1",
        "IK5*A",
        "AK2*837*0002*005010X222A1",
        "IK5*A",
        "AK9*A*1*1*1",
    ]
    with pytest.raises(ValidationError, match="AK2 loops"):
        read_one(wrap(body))


@pytest.mark.parametrize("version", ["005010X231", "005010X231A1"])
def test_both_releases_are_read(version):
    ack = read_one(wrap(["AK1*HC*1*005010X222A1", "AK9*A*0*0*0"], version))
    assert ack.header.st_segment.implementation_convention_reference == version


@pytest.mark.parametrize("code", ["A", "E", "M", "R", "W", "X"])
def test_ik501_codes(code):
    assert (
        Ik5Segment(
            transaction_set_acknowledgment_code=code
        ).transaction_set_acknowledgment_code
        == code
    )


@pytest.mark.parametrize("code", ["P", "Q", "", "AA"])
def test_ik501_rejects_other_values(code):
    with pytest.raises(ValidationError):
        Ik5Segment(transaction_set_acknowledgment_code=code)


@pytest.mark.parametrize("code", ["A", "E", "M", "P", "R", "W", "X"])
def test_ak901_codes(code):
    segment = Ak9Segment(
        functional_group_acknowledge_code=code,
        number_of_transaction_sets_included="1",
        number_of_received_transaction_sets="1",
        number_of_accepted_transaction_sets="0",
    )
    assert segment.functional_group_acknowledge_code == code


def test_ak901_rejects_other_values():
    with pytest.raises(ValidationError):
        Ak9Segment(
            functional_group_acknowledge_code="Q",
            number_of_transaction_sets_included="1",
            number_of_received_transaction_sets="1",
            number_of_accepted_transaction_sets="0",
        )


@pytest.mark.parametrize("code", ["8", "I9", "Z1"])
def test_ik304_listed_and_unlisted_codes(code):
    segment = Ik3Segment(
        segment_id_code="NM1",
        segment_position_in_transaction_set="7",
        loop_identifier_code="2010BA",
        implementation_segment_syntax_error_code=code,
    )
    assert segment.implementation_segment_syntax_error_code == code
    assert segment.loop_identifier_code == "2010BA"


@pytest.mark.parametrize("code", ["", "ABCD"])
def test_error_codes_reject_empty_and_long_values(code):
    with pytest.raises(ValidationError):
        Ik4Segment(
            position_in_segment=["2"],
            implementation_data_element_syntax_error_code=code,
        )


@pytest.mark.parametrize(
    "body",
    [
        ["AK1*HC*١*005010X222A1", "AK9*A*0*0*0"],  # Arabic-Indic digit in AK102
        ["AK1*HC*1*005010X222A1", "AK9*A*١*0*0"],  # in AK902
        [
            "AK1*HC*1*005010X222A1",
            "AK2*837*0001",
            "IK3*CLM*２*2300*8",
            "IK5*R*5",
            "AK9*R*1*1*0",
        ],  # full-width in IK302
    ],
)
def test_numbers_accept_ascii_digits_only(body):
    with pytest.raises(ValidationError):
        read_one(wrap(body))


def test_written_999_gets_functional_identifier_fa():
    ack = read_sample("accepted.999")
    written = write_transactions([ack], sender_id="PAYERSIM01", receiver_id="SUBMTR01")
    assert "~GS*FA*PAYERSIM01*SUBMTR01*" in written.replace("\n", "")
    assert (
        read_one(written).footer.ak9_segment.number_of_accepted_transaction_sets == "2"
    )


def test_ta1_segment_round_trip():
    ta1 = Ta1Segment(
        interchange_control_number="000000731",
        interchange_date="261204",
        interchange_time="2210",
        interchange_acknowledgment_code="R",
        interchange_note_code="006",
    )
    assert ta1.x12() == "TA1*000000731*261204*2210*R*006~"


@pytest.mark.parametrize(
    "field, value",
    [
        ("interchange_control_number", "731"),
        ("interchange_control_number", "٠٠٠٠٠٠٧٣١"),
        ("interchange_date", "20261204"),
        ("interchange_time", "22:10"),
        ("interchange_acknowledgment_code", "P"),
        ("interchange_note_code", "6"),
    ],
)
def test_ta1_segment_rejects_bad_values(field, value):
    values = {
        "interchange_control_number": "000000731",
        "interchange_date": "261204",
        "interchange_time": "2210",
        "interchange_acknowledgment_code": "A",
        "interchange_note_code": "000",
    }
    values[field] = value
    with pytest.raises(ValidationError):
        Ta1Segment(**values)
