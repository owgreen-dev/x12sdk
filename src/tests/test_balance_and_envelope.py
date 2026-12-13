"""
Found by the 2026-12-11 red-team run: files that passed as valid while a
claim's lines, a claim, or a set was moved, dropped or altered.

Pinned here:
- the 835 balances its service lines (SVC02 less CAS is SVC03), each claim
  against its lines (the line payments less claim-level CAS is CLP04), and
  the payment total (BPR02 is the claim payments less PLB), so a service line
  moved to another claim, or a dropped claim, is refused;
- a claim segment after PLB is refused instead of attached to the last claim;
- the reader refuses anything after the IEA, an SE02 that differs from ST02,
  a repeated ST02 in one group, and a line break inside a segment;
- a line break can't be the element, component or repetition separator;
- a trailing newline in its own read chunk is still read.

Every input is generated, edited inline.
"""

from typing import List

import pytest

from x12sdk import generate
from x12sdk.config import get_config
from x12sdk.io import X12ModelReader
from x12sdk.models import X12Delimiters
from x12sdk.parsing import X12ParseException
from x12sdk.validation import check


def segments_of(x12: str) -> List[str]:
    return [s.strip() for s in x12.split("~") if s.strip()]


def join(parts: List[str]) -> str:
    return "~\n".join(parts) + "~\n"


def recount(parts: List[str]) -> List[str]:
    """SE01 recounted for every set."""
    out, start = list(parts), None
    for i, s in enumerate(out):
        if s.startswith("ST*"):
            start = i
        elif s.startswith("SE*") and start is not None:
            fields = s.split("*")
            fields[1] = str(i - start + 1)
            out[i] = "*".join(fields)
    return out


def read_all(x12: str):
    with X12ModelReader(x12, allow_paths=False) as reader:
        return list(reader.models())


def remittance() -> List[str]:
    return segments_of(generate.generate_835(seed=3, claims=4))


# --- 835 balancing -------------------------------------------------------------


def test_generated_remittances_balance():
    for seed in range(1, 21):
        assert check(
            generate.generate_835(seed=seed, claims=5), allow_paths=False
        ).valid


def test_service_line_moved_to_another_claim_is_refused():
    parts = remittance()
    clp = [i for i, s in enumerate(parts) if s.startswith("CLP*")]
    line = [i for i in range(clp[1], clp[2]) if parts[i].startswith("SVC*")][-1]
    moved = parts.pop(line)
    parts.insert(clp[1], moved)
    result = check(join(parts), allow_paths=False)
    assert not result.valid
    assert any("balance" in p.message for p in result.problems)


def test_dropped_claim_is_refused():
    parts = remittance()
    lx = [i for i, s in enumerate(parts) if s.startswith("LX*")]
    clp = [i for i, s in enumerate(parts) if s.startswith("CLP*")]
    end = clp[1] if len(lx) == 1 else lx[1]
    del parts[clp[0] : end]
    result = check(join(recount(parts)), allow_paths=False)
    assert not result.valid
    assert any("BPR02" in p.message for p in result.problems)


def test_service_line_payment_must_balance():
    parts = remittance()
    i = next(i for i, s in enumerate(parts) if s.startswith("SVC*"))
    fields = parts[i].split("*")
    fields[3] = str(round(float(fields[3]) + 1, 2))
    parts[i] = "*".join(fields)
    result = check(join(parts), allow_paths=False)
    assert not result.valid
    assert any("SVC03" in p.message for p in result.problems)


@pytest.mark.parametrize(
    "late", ["SVC*HC:99213*10.00*10.00", "CLP*X1*1*1*1**12*Z", "LX*9"]
)
def test_claim_segment_after_plb_is_refused(late):
    parts = remittance()
    se = next(i for i, s in enumerate(parts) if s.startswith("SE*"))
    parts[se:se] = ["PLB*1234567893*20261231*WO:ABC*0", late]
    counted = recount(parts)
    # SE01 counting every segment, or only what the model would hold: both
    # are refused, never read with the segment attached to the last claim
    i = next(i for i, s in enumerate(counted) if s.startswith("SE*"))
    fields = counted[i].split("*")
    short = list(counted)
    short[i] = "*".join([fields[0], str(int(fields[1]) - 1), fields[2]])
    for attempt in (counted, short):
        with pytest.raises((X12ParseException, ValueError)):
            read_all(join(attempt))


# --- envelope -------------------------------------------------------------------


def claims() -> List[str]:
    return segments_of(generate.generate_837p(seed=2, claims=1))


def test_set_after_iea_is_refused():
    parts = claims()
    st = next(i for i, s in enumerate(parts) if s.startswith("ST*"))
    se = next(i for i, s in enumerate(parts) if s.startswith("SE*"))
    extra = parts[st : se + 1]
    with pytest.raises(X12ParseException, match="after the interchange's IEA"):
        read_all(join(parts + extra))
    gs = parts[1]
    with pytest.raises(X12ParseException, match="after the interchange's IEA"):
        read_all(join(parts + [gs] + extra + ["GE*1*" + gs.split("*")[6]]))


def test_se02_must_match_st02():
    parts = claims()
    i = next(i for i, s in enumerate(parts) if s.startswith("SE*"))
    parts[i] = parts[i].rsplit("*", 1)[0] + "*9999"
    with pytest.raises(X12ParseException, match="SE02"):
        read_all(join(parts))
    assert not check(join(parts), allow_paths=False).valid


def test_repeated_st02_in_a_group_is_refused():
    parts = claims()
    st = next(i for i, s in enumerate(parts) if s.startswith("ST*"))
    se = next(i for i, s in enumerate(parts) if s.startswith("SE*"))
    ge = next(i for i, s in enumerate(parts) if s.startswith("GE*"))
    parts[ge:ge] = parts[st : se + 1]
    parts[ge + (se - st + 1)] = "GE*2*" + parts[-2].split("*")[2]
    with pytest.raises(X12ParseException, match="same control number"):
        read_all(join(parts))


@pytest.mark.parametrize("line_break", ["\n", "\r\n", "\r"])
def test_line_break_inside_a_segment_is_refused(line_break):
    parts = claims()
    i = next(i for i, s in enumerate(parts) if s.startswith("NM1*IL"))
    fields = parts[i].split("*")
    fields[3] = fields[3][:2] + line_break + fields[3][2:]
    parts[i] = "*".join(fields)
    with pytest.raises(X12ParseException, match="line break inside a segment"):
        read_all(join(parts))
    assert not check(join(parts), allow_paths=False).valid


@pytest.mark.parametrize(
    "role", ["element_separator", "component_separator", "repetition_separator"]
)
@pytest.mark.parametrize("line_break", ["\n", "\r"])
def test_a_line_break_is_not_a_separator(role, line_break):
    values = {
        "element_separator": "*",
        "repetition_separator": "^",
        "segment_terminator": "~",
        "component_separator": ":",
    }
    values[role] = line_break
    with pytest.raises(ValueError, match="line break"):
        X12Delimiters(**values)


def test_newline_as_isa16_is_refused():
    text = join(claims())
    isa16 = text.index("*:~")  # ISA16 then the terminator, at the end of the ISA
    changed = text[: isa16 + 1] + "\n" + text[isa16 + 2 :]
    assert not check(changed, allow_paths=False).valid


def test_trailing_newline_in_its_own_chunk_is_read(monkeypatch):
    text = generate.generate_837p(seed=2, claims=1).rstrip("\n")
    config = get_config()
    monkeypatch.setattr(config, "x12_reader_buffer_size", len(text))
    assert len(read_all(text + "\n")) == 1
    assert len(read_all(text + "\r\n\r\n")) == 1


# --- ISA11 (found by the 2026-12-12 red-team run) ------------------------------


@pytest.mark.parametrize("character", ["0", "A", " "])
def test_5010_repetition_separator_must_not_be_data(character):
    text = generate.generate_270(seed=1, members=1)
    assert text[82] == "^"  # ISA11, the repetition separator
    changed = text[:82] + character + text[83:]
    with pytest.raises(ValueError, match="ISA11|repetition_separator"):
        read_all(changed)
    assert not check(changed, allow_paths=False).valid


def test_4010_standards_identifier_u_is_still_read():
    import os

    from .support import resources_directory

    folder = os.path.join(resources_directory, "837_004010X098A1")
    name = sorted(os.listdir(folder))[0]
    with open(os.path.join(folder, name)) as f:
        text = f.read()
    # ISA11 U and ISA12 00401, as a 4010 interchange carries them
    assert text[84:89] in ("00401", "00501")
    with_u = text[:82] + "U*00401" + text[89:]
    assert read_all(with_u)
