"""
A segment that follows the LE closing an LS to LE envelope in a 271
005010X279A1 eligibility loop (2110C for a subscriber, 2110D for a dependent)
is out of order. The error must say so directly, naming the segment, "after LE"
and the loop, rather than only reporting a wrong SE segment count. Controls
cover the same segments placed where they are allowed.
"""

import pytest
from pydantic import ValidationError

from x12sdk.io import X12ModelReader
from x12sdk.parsing import X12ParseException
from x12sdk.v5010.x12_271_005010X279A1.loops import Loop2120CBlock

from .test_repeats_eligibility import EB, LS_BLOCK, build, entity, members, parse

SECOND_LS = ["LS*2120", "NM1*P3*1*POE*PAULA****SV*PROV002", "LE*2120"]

SEGMENTS = {
    "REF": "REF*6P*GROUP001",
    "DTP": "DTP*291*D8*20260101",
    "MSG": "MSG*EXAMPLE FREE TEXT",
    "N3": "N3*1 EXAMPLE STREET",
}
LEVELS = {"C": "2110C", "D": "2110D"}

LEVEL_IDS = list(LEVELS)
NAME_IDS = list(SEGMENTS)


def error_text(body: list) -> str:
    text, _ = build("271", body)
    with pytest.raises(Exception) as info:
        with X12ModelReader(text) as reader:
            list(reader.models())
    return str(info.value)


@pytest.mark.parametrize("name", NAME_IDS)
@pytest.mark.parametrize("level", LEVEL_IDS)
def test_segment_after_le_names_segment_and_loop(level, name):
    body = entity(level, EB, *LS_BLOCK, SEGMENTS[name])
    message = error_text(body)
    assert "after LE" in message
    assert f"{name} after LE" in message
    assert LEVELS[level] in message
    assert "SE segment count" not in message


@pytest.mark.parametrize("name", NAME_IDS)
@pytest.mark.parametrize("level", LEVEL_IDS)
def test_segment_after_second_le_is_reported(level, name):
    body = entity(level, EB, *LS_BLOCK, *SECOND_LS, SEGMENTS[name])
    message = error_text(body)
    assert f"{name} after LE" in message
    assert LEVELS[level] in message
    assert "SE segment count" not in message


# Controls: these parse today and must still parse after the fix.


@pytest.mark.parametrize("name", ["REF", "DTP", "MSG"])
@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_segment_before_ls_parses(level, name):
    body = entity(level, EB, SEGMENTS[name], *LS_BLOCK)
    text, _ = build("271", body)
    assert len(parse(text)) == 1


@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_n3_inside_ls_envelope_parses(level):
    block = [LS_BLOCK[0], LS_BLOCK[1], SEGMENTS["N3"], LS_BLOCK[2]]
    text, _ = build("271", entity(level, EB, *block))
    assert len(parse(text)) == 1


@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_two_ls_le_envelopes_parse(level):
    text, _ = build("271", entity(level, EB, *LS_BLOCK, *SECOND_LS))
    assert len(parse(text)) == 1


@pytest.mark.parametrize("name", ["REF", "DTP", "MSG"])
def test_control_dependent_file_with_fine_subscriber_parses(name):
    # Subscriber detail holds a complete envelope; the segment sits after an
    # EB in the dependent, not after an LE.
    body = members("D", [EB, *LS_BLOCK], [EB, SEGMENTS[name]])
    text, _ = build("271", body)
    assert len(parse(text)) == 1


@pytest.mark.parametrize("name", ["REF", "DTP", "MSG"])
@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_segment_after_eb_parses(level, name):
    text, _ = build("271", entity(level, EB, SEGMENTS[name]))
    assert len(parse(text)) == 1


# A segment between LS and the first NM1 of the envelope.


@pytest.mark.parametrize("name", NAME_IDS)
@pytest.mark.parametrize("level", LEVEL_IDS)
def test_segment_between_ls_and_nm1_names_segment_and_loop(level, name):
    block = [LS_BLOCK[0], SEGMENTS[name], LS_BLOCK[1], LS_BLOCK[2]]
    message = error_text(entity(level, EB, *block))
    assert f"{name} inside the LS to LE envelope" in message
    assert LEVELS[level] in message
    assert "after LE" not in message
    assert "SE segment count" not in message


@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_ls_with_nm1_only_parses(level):
    text, _ = build("271", entity(level, EB, *LS_BLOCK))
    assert len(parse(text)) == 1


@pytest.mark.parametrize("name", NAME_IDS)
@pytest.mark.parametrize("level", LEVEL_IDS)
def test_same_name_before_nm1_and_after_le_reports_inside_wording(level, name):
    block = [LS_BLOCK[0], SEGMENTS[name], LS_BLOCK[1], LS_BLOCK[2], SEGMENTS[name]]
    message = error_text(entity(level, EB, *block))
    assert f"{name} inside the LS to LE envelope" in message
    assert LEVELS[level] in message
    assert "SE segment count" not in message


# An NM1 (a further 2120 loop) after LE.


def raised(body: list) -> BaseException:
    text, _ = build("271", body)
    with pytest.raises(Exception) as info:
        parse(text)
    return info.value


@pytest.mark.parametrize("second", [False, True])
@pytest.mark.parametrize("level", LEVEL_IDS)
def test_nm1_after_le_is_reported(level, second):
    extra = SECOND_LS if second else []
    nm1 = "NM1*P3*1*TOE*TINA****SV*PROV003"
    error = raised(entity(level, EB, *LS_BLOCK, *extra, nm1))
    assert isinstance(error, X12ParseException)
    assert "NM1 after LE" in str(error)
    assert LEVELS[level] in str(error)
    assert "SE segment count" not in str(error)


@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_nm1_without_ls_envelope_parses(level):
    nm1 = ["NM1*P3*1*ROE*RICHARD****SV*PROV001", "NM1*P3*1*POE*PAULA****SV*PROV002"]
    text, _ = build("271", entity(level, EB, *nm1))
    assert len(parse(text)) == 1


@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_two_envelopes_each_with_own_nm1_parse(level):
    text, _ = build("271", entity(level, EB, *LS_BLOCK, *SECOND_LS))
    assert len(parse(text)) == 1


# The envelope validator called directly.


def test_block_validator_non_string_key_does_not_raise_attribute_error():
    # Measured: the model ignores the extra key and builds an empty block; the
    # point is that a non-string key never reaches str.endswith unguarded.
    try:
        block = Loop2120CBlock.model_validate({1: 2})
    except ValidationError:
        return
    assert isinstance(block, Loop2120CBlock)


def test_block_validator_unknown_ref_key_names_ref():
    with pytest.raises(ValidationError) as info:
        Loop2120CBlock.model_validate({"ls_segment": None, "ref_segment": []})
    assert "REF" in str(info.value)


# Reading with output_delimiters on.


@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_output_delimiters_with_ls_envelope_parses(level):
    text, _ = build("271", entity(level, EB, *LS_BLOCK))
    with X12ModelReader(text, output_delimiters=True) as reader:
        assert len(list(reader.models())) == 1
