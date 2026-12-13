"""
Found by the 2026-12-12 red-team run, on the writer, validation, the 999
builder and the MCP server.

Pinned here:
- the 999 builder keeps segments with no identifier, so stray data is
  reported instead of dropped, and acknowledges a group labelled FA unless
  every set in it is an acknowledgment;
- a control or invisible formatting character in data is refused by the
  readers and reported by the 999 as IK4 code 6, never copied;
- dates without a format qualifier (BPR16, PLB02, DTM02), BGN03/BGN04 and
  GS04 are checked;
- delimiters must be visible ASCII or the ASCII separator controls;
- the writer refuses line breaks in values and values of types it can't
  write, and the ISA refuses separators that clash and writes custom
  delimiters;
- parse_x12 answers with a pointer to the smaller tools past its output cap.

Every input is generated, edited inline.
"""

from typing import List

import pytest

from x12sdk import generate
from x12sdk.acknowledge import acknowledge_999, acknowledge_ta1
from x12sdk.io import X12ModelReader, write_transactions
from x12sdk.models import X12Delimiters
from x12sdk.parsing import X12ParseException
from x12sdk.v5010.segments import IsaSegment, RefSegment
from x12sdk.validation import check


def segments_of(x12: str) -> List[str]:
    return [s.strip() for s in x12.split("~") if s.strip()]


def join(parts: List[str]) -> str:
    return "~\n".join(parts) + "~\n"


def read_all(x12: str):
    with X12ModelReader(x12, allow_paths=False) as reader:
        return list(reader.models())


def reply_lines(x12: str) -> List[str]:
    return segments_of(acknowledge_999(x12, allow_paths=False))


def claims() -> List[str]:
    return segments_of(generate.generate_837p(seed=4, claims=1))


# --- the 999 builder --------------------------------------------------------------


@pytest.mark.parametrize("where", ["inside the set", "between SE and GE", "after IEA"])
def test_segment_with_no_identifier_is_not_dropped(where):
    parts = claims()
    stray = "*STRAY*DATA"
    if where == "inside the set":
        parts.insert(
            next(i for i, s in enumerate(parts) if s.startswith("CLM*")), stray
        )
    elif where == "between SE and GE":
        parts.insert(next(i for i, s in enumerate(parts) if s.startswith("GE*")), stray)
    else:
        parts.append(stray)
    x12 = join(parts)
    assert not check(x12, allow_paths=False).valid
    lines = reply_lines(x12)
    ta1 = segments_of(acknowledge_ta1(x12, allow_paths=False))
    accepted = "AK9*A*1*1*1" in lines and any(
        s.startswith("TA1*") and "*A*000" in s for s in ta1
    )
    assert not accepted


def test_group_labelled_fa_holding_claims_is_acknowledged():
    parts = claims()
    gs = next(i for i, s in enumerate(parts) if s.startswith("GS*"))
    parts[gs] = parts[gs].replace("GS*HC*", "GS*FA*", 1)
    lines = reply_lines(join(parts))
    assert any(s.startswith("AK1*FA*") for s in lines)


def test_group_of_acknowledgments_is_not_acknowledged():
    import os

    from .support import resources_directory

    path = os.path.join(resources_directory, "999_005010X231A1", "accepted.999")
    with open(path) as f:
        text = f.read()
    with pytest.raises(ValueError, match="no functional group"):
        acknowledge_999(text, allow_paths=False)


@pytest.mark.parametrize("hidden", ["‮", "​", "\x07", "\U000e0041", "﻿"])
def test_invisible_character_is_refused_and_reported(hidden):
    parts = claims()
    i = next(i for i, s in enumerate(parts) if s.startswith("NM1*IL"))
    fields = parts[i].split("*")
    fields[3] = fields[3][:2] + hidden + fields[3][2:]
    parts[i] = "*".join(fields)
    x12 = join(parts)
    with pytest.raises(X12ParseException, match="invisible"):
        read_all(x12)
    assert not check(x12, allow_paths=False).valid
    lines = reply_lines(x12)
    assert any(s.startswith("IK4*3**6") for s in lines)
    assert all(hidden not in s for s in lines)


# --- dates ---------------------------------------------------------------------------


def remittance() -> List[str]:
    return segments_of(generate.generate_835(seed=4, claims=1))


@pytest.mark.parametrize("value", ["20261301", "NOTADATE", "２０２６０１０１"])
def test_bpr16_is_checked(value):
    parts = remittance()
    i = next(i for i, s in enumerate(parts) if s.startswith("BPR*"))
    fields = parts[i].split("*")
    fields += [""] * (17 - len(fields))  # trailing empty elements are left off
    fields[16] = value
    parts[i] = "*".join(fields)
    assert not check(join(parts), allow_paths=False).valid


@pytest.mark.parametrize("value", ["20261301", "NOTADATE"])
def test_plb02_is_checked(value):
    parts = remittance()
    se = next(i for i, s in enumerate(parts) if s.startswith("SE*"))
    bpr = next(i for i, s in enumerate(parts) if s.startswith("BPR*"))
    fields = parts[bpr].split("*")
    # keep the payment total balanced: a zero PLB adjustment
    parts[se:se] = [f"PLB*1234567893*{value}*WO:ABC*0"]
    count = parts[se + 1].split("*")
    count[1] = str(int(count[1]) + 1)
    parts[se + 1] = "*".join(count)
    parts[bpr] = "*".join(fields)
    assert not check(join(parts), allow_paths=False).valid


@pytest.mark.parametrize(
    "element, value", [(3, "NOTADATE"), (3, "20261301"), (4, "12:00"), (4, "1")]
)
def test_bgn_date_and_time_are_checked(element, value):
    parts = segments_of(generate.generate_834(seed=4, enrollees=1))
    i = next(i for i, s in enumerate(parts) if s.startswith("BGN*"))
    fields = parts[i].split("*")
    fields[element] = value
    parts[i] = "*".join(fields)
    assert not check(join(parts), allow_paths=False).valid


def test_gs04_is_checked():
    parts = claims()
    gs = next(i for i, s in enumerate(parts) if s.startswith("GS*"))
    fields = parts[gs].split("*")
    fields[4] = "NOTADATE"
    parts[gs] = "*".join(fields)
    with pytest.raises(X12ParseException, match="GS04"):
        read_all(join(parts))


# --- delimiters ---------------------------------------------------------------------


@pytest.mark.parametrize("character", ["\x00", "\t", "　", "¦", "\x7f"])
@pytest.mark.parametrize("role", ["component_separator", "repetition_separator"])
def test_delimiters_must_be_visible_ascii(role, character):
    values = {
        "element_separator": "*",
        "repetition_separator": "^",
        "segment_terminator": "~",
        "component_separator": ":",
    }
    values[role] = character
    with pytest.raises(ValueError, match="visible ASCII"):
        X12Delimiters(**values)


def test_ascii_separator_controls_are_still_delimiters():
    X12Delimiters(
        element_separator="\x1d",
        repetition_separator="\x1f",
        segment_terminator="\x1c",
        component_separator="\x1e",
    )


# --- the writer ------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["A\nB", "A\r\nB", "A\rB"])
def test_writer_refuses_a_line_break_in_a_value(value):
    ref = RefSegment(
        reference_identification_qualifier="EA", reference_identification="X"
    )
    ref.reference_identification = value  # assignment is not validated
    with pytest.raises(ValueError, match="line break"):
        ref.x12()


@pytest.mark.parametrize("value", [b"X~REF*ZZ*INJECTED", ("A", "B"), {"A"}])
@pytest.mark.filterwarnings("ignore:Pydantic serializer warnings")
def test_writer_refuses_values_it_cannot_write(value):
    ref = RefSegment(
        reference_identification_qualifier="EA", reference_identification="X"
    )
    ref.reference_identification = value
    with pytest.raises(ValueError, match="can't be written"):
        ref.x12()


def isa(**changes) -> IsaSegment:
    values = dict(
        authorization_information_qualifier="00",
        authorization_information=" " * 10,
        security_information_qualifier="00",
        security_information=" " * 10,
        interchange_sender_qualifier="ZZ",
        interchange_sender_id="SENDER".ljust(15),
        interchange_receiver_qualifier="ZZ",
        interchange_receiver_id="RECEIVER".ljust(15),
        interchange_date="261212",
        interchange_time="0930",
        repetition_separator="^",
        interchange_control_version_number="00501",
        interchange_control_number="000000001",
        acknowledgment_requested="0",
        interchange_usage_indicator="T",
        component_element_separator=":",
    )
    values.update(changes)
    return IsaSegment(**values)


@pytest.mark.parametrize(
    "changes",
    [
        {"repetition_separator": "~"},
        {"component_element_separator": "*"},
        {"component_element_separator": "^"},
    ],
)
def test_isa_refuses_clashing_separators(changes):
    with pytest.raises(ValueError, match="ISA11 and ISA16"):
        isa(**changes).x12()


def test_isa_time_must_be_four_digits():
    with pytest.raises(ValueError):
        isa(interchange_time="093000000")


def test_isa_writes_custom_delimiters():
    delimiters = X12Delimiters(
        element_separator="|",
        repetition_separator="^",
        segment_terminator="?",
        component_separator=":",
    )
    written = isa().x12(delimiters)
    assert written.startswith("ISA|00|")
    assert written.endswith("?")
    assert len(written) == 106


def test_written_interchange_reads_back():
    models = read_all(generate.generate_835(seed=4, claims=2))
    text = write_transactions(models, sender_id="SENDER", receiver_id="RECEIVER")
    assert len(read_all(text)) == 1


# --- MCP ---------------------------------------------------------------------------------


def test_parse_x12_output_is_capped(monkeypatch):
    from x12sdk import mcp_server

    monkeypatch.setattr(mcp_server, "MAX_OUTPUT_CHARS", 1000)
    answer = mcp_server.parse_x12(generate.generate_835(seed=4, claims=3))
    assert answer["transactions"] == []
    assert "list_claims" in answer["errors"][0]["message"]
