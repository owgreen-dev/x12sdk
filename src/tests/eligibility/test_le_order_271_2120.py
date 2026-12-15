"""
A segment placed inside the 271 Loop 2120 LS to LE envelope that is not part
of Loop 2120 (such as REF, MSG, or DTP after NM1 in Loop 2120C or 2120D) is out
of order and must be refused, naming the misplaced segment and the loop,
rather than only failing with a wrong SE segment count or being dropped silently.
Controls cover allowed segments inside Loop 2120 (N3, N4, PER, PRV).
"""

import pytest
from pydantic import ValidationError

from x12sdk.io import X12ModelReader
from x12sdk.v5010.x12_271_005010X279A1.loops import Loop2120C, Loop2120D
from x12sdk.validation import check

from .test_repeats_eligibility import EB, build, entity, parse

STRAY_SEGMENTS = {
    "REF": "REF*6P*GROUP001",
    "DTP": "DTP*291*D8*20260101",
    "MSG": "MSG*EXAMPLE FREE TEXT",
    "AMT": "AMT*T3*50.00",
}

LEVELS = {
    "C": "2120C",
    "D": "2120D",
}

LEVEL_IDS = list(LEVELS)
STRAY_IDS = list(STRAY_SEGMENTS)


def make_envelope(level: str, stray_segment: str) -> list:
    ls_tag = "2120"
    nm1 = (
        "NM1*P3*1*DOE*JANE****SV*PROV001"
        if level == "C"
        else "NM1*P3*1*SMITH*BABY****SV*PROV002"
    )
    return [f"LS*{ls_tag}", nm1, stray_segment, f"LE*{ls_tag}"]


def error_text(body: list) -> str:
    text, _ = build("271", body)
    with pytest.raises(Exception) as info:
        with X12ModelReader(text) as reader:
            list(reader.models())
    return str(info.value)


@pytest.mark.parametrize("stray_name", STRAY_IDS)
@pytest.mark.parametrize("level", LEVEL_IDS)
def test_stray_segment_in_loop_2120_names_segment_and_loop(level, stray_name):
    block = make_envelope(level, STRAY_SEGMENTS[stray_name])
    body = entity(level, EB, *block)
    message = error_text(body)

    assert stray_name in message
    assert LEVELS[level] in message
    assert "SE segment count" not in message


@pytest.mark.parametrize("stray_name", STRAY_IDS)
@pytest.mark.parametrize("level", LEVEL_IDS)
def test_stray_segment_in_loop_2120_rejected_even_if_se_count_matches(
    level, stray_name
):
    block = make_envelope(level, STRAY_SEGMENTS[stray_name])
    body = entity(level, EB, *block)
    text, segs = build("271", body)

    # If SE segment count is adjusted down by 1, the file must not be silently accepted
    assert f"~SE*{len(segs)}*" in text
    text_adjusted = text.replace(f"~SE*{len(segs)}*", f"~SE*{len(segs) - 1}*", 1)
    result = check(text_adjusted)
    assert not result.valid
    messages = " ".join(p.message for p in result.problems)
    assert stray_name in messages
    assert LEVELS[level] in messages
    assert "SE segment count" not in messages


# Controls: valid segments in Loop 2120


@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_valid_2120_nm1_only(level):
    block = [
        "LS*2120",
        "NM1*P3*1*DOE*JANE****SV*PROV001",
        "LE*2120",
    ]
    body = entity(level, EB, *block)
    text, _ = build("271", body)
    assert len(parse(text)) == 1


@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_valid_2120_with_n3_n4_per_prv(level):
    block = [
        "LS*2120",
        "NM1*P3*1*DOE*JANE****SV*PROV001",
        "N3*100 MAIN STREET",
        "N4*ANYTOWN*TX*12345",
        "PER*IC*CONTACT*TE*5551234567",
        "PRV*AD*PXC*207Q00000X",
        "LE*2120",
    ]
    body = entity(level, EB, *block)
    text, _ = build("271", body)
    assert len(parse(text)) == 1


@pytest.mark.parametrize("level", LEVEL_IDS)
def test_control_valid_2120_with_output_delimiters(level):
    block = [
        "LS*2120",
        "NM1*P3*1*DOE*JANE****SV*PROV001",
        "N3*100 MAIN STREET",
        "N4*ANYTOWN*TX*12345",
        "PER*IC*CONTACT*TE*5551234567",
        "PRV*AD*PXC*207Q00000X",
        "LE*2120",
    ]
    body = entity(level, EB, *block)
    text, _ = build("271", body)
    with X12ModelReader(text, output_delimiters=True) as reader:
        assert len(list(reader.models())) == 1


@pytest.mark.parametrize("loop_cls", [Loop2120C, Loop2120D])
def test_loop_2120_validator_handles_non_string_key_and_names_stray(loop_cls):
    with pytest.raises(ValidationError) as info:
        loop_cls.model_validate({1: 2, "ref_segment": {}})
    assert "REF" in str(info.value)
