"""
x12sdk.acknowledge: the TA1 and the 999 for a received interchange.

Pinned here:
- a clean file of every generated type gets IK5 A, AK9 A and TA1 A/000, and
  the 999 reads back as an ImplementationAcknowledgment;
- the reply's envelope swaps sender and receiver, keeps the usage indicator,
  and the 999 is in a functional group with GS01 FA and GS08 005010X231A1;
- an element error gives IK3 (segment, position counting ST as 1, loop) and
  IK4 (element position, code); inside an 837 claim, CTX names the claim by
  CLM01;
- a required segment that is absent gives IK304 3, an unknown segment 1;
- set-level problems: SE01 wrong (4), SE02 differs (3), no SE (2), set not
  supported (1), version not supported (I6), duplicate ST02 (23);
- a rule that spans segments rejects the set with I5 and no IK3;
- AK9 is A, P or R with counts, and R with AK905 for a group envelope
  error (GE missing 3, GE02 differs 4, GE01 wrong 5);
- report_accepted_sets=False leaves accepted sets out;
- the TA1 note codes for a sound envelope and for 001, 014, 017, 021, 023
  and 024;
- no rejected value is ever copied into a 999, and a received value that
  cannot be written back safely is left out rather than breaking the reply;
- input that is not X12 raises ValueError, and allow_paths=False never
  reads a file.

Every input is generated or built inline from invented values.
"""

import datetime
from typing import List

import pytest

from x12sdk.acknowledge import acknowledge_999, acknowledge_ta1
from x12sdk.generate import (
    generate_270,
    generate_271,
    generate_276,
    generate_277,
    generate_834,
    generate_835,
    generate_837d,
    generate_837i,
    generate_837p,
)
from x12sdk.io import X12ModelReader
from x12sdk.v5010.segments import N4Segment
from x12sdk.v5010.x12_999_005010X231A1.transaction_set import (
    ImplementationAcknowledgment,
)

WHEN = datetime.datetime(2026, 12, 5, 9, 15)


def segments(x12: str) -> List[str]:
    return [s for s in x12.replace("\n", "").split("~") if s]


def join(parts: List[str]) -> str:
    return "~\n".join(parts) + "~"


def index_of(parts: List[str], prefix: str, nth: int = 0) -> int:
    return [i for i, s in enumerate(parts) if s.startswith(prefix)][nth]


def set_element(parts: List[str], prefix: str, element: int, value: str, nth=0):
    i = index_of(parts, prefix, nth)
    fields = parts[i].split("*")
    fields[element] = value
    parts[i] = "*".join(fields)


def fix_se_count(parts: List[str]) -> None:
    """Recounts SE01 for every set after the parts were edited."""
    start = None
    for i, s in enumerate(parts):
        if s.startswith("ST*"):
            start = i
        elif s.startswith("SE*") and start is not None:
            fields = s.split("*")
            fields[1] = str(i - start + 1)
            parts[i] = "*".join(fields)


def position_in_set(parts: List[str], index: int) -> int:
    st = max(i for i in range(index + 1) if parts[i].startswith("ST*"))
    return index - st + 1


def answer(x12: str, **kwargs) -> List[str]:
    """The 999's segments from AK1 to AK9."""
    return [
        s
        for s in segments(acknowledge_999(x12, created=WHEN, **kwargs))
        if s[:3] in ("AK1", "AK2", "IK3", "IK4", "CTX", "IK5", "AK9")
    ]


def ta1(x12: str) -> str:
    (segment,) = [
        s for s in segments(acknowledge_ta1(x12, created=WHEN)) if s.startswith("TA1")
    ]
    return segment


def claims(n: int = 3) -> List[str]:
    return segments(generate_837p(seed=1, claims=n))


GENERATED = {
    "837p": lambda: generate_837p(seed=3, claims=4),
    "837i": lambda: generate_837i(seed=3, claims=4),
    "837d": lambda: generate_837d(seed=3, claims=4),
    "835": lambda: generate_835(seed=3, claims=4),
    "834": lambda: generate_834(seed=3),
    "270": lambda: generate_270(seed=3),
    "271": lambda: generate_271(seed=3),
    "276": lambda: generate_276(seed=3),
    "277": lambda: generate_277(seed=3),
}


@pytest.mark.parametrize("kind", sorted(GENERATED))
def test_clean_files_are_accepted(kind):
    received = GENERATED[kind]()
    reply = acknowledge_999(received, created=WHEN)
    with X12ModelReader(reply) as reader:
        (ack,) = list(reader.models())
    assert isinstance(ack, ImplementationAcknowledgment)
    assert [
        loop.ik5_segment.transaction_set_acknowledgment_code for loop in ack.loop_2000
    ] == ["A"]
    assert ack.footer.ak9_segment.functional_group_acknowledge_code == "A"
    assert ta1(received).endswith("*A*000")


def test_reply_envelope():
    received = generate_837p(seed=1, claims=2)
    reply = segments(
        acknowledge_999(received, created=WHEN, interchange_control_number="42")
    )
    isa = reply[0].split("*")
    assert (isa[5], isa[6].strip(), isa[7], isa[8].strip()) == (
        "30",
        "SYNTHETICPAYER",
        "30",
        "SYNTHETICPROV",
    )
    assert (isa[13], isa[14], isa[15]) == ("000000042", "0", "T")
    gs = reply[1].split("*")
    assert (gs[1], gs[8]) == ("FA", "005010X231A1")
    assert reply[3] == "AK1*HC*1*005010X222A2"
    assert reply[-1] == "IEA*1*000000042"


def test_element_error_inside_a_claim_names_the_claim():
    parts = claims(3)
    line = index_of(parts, "SV1*", 1)
    claim_start = max(i for i in range(line) if parts[i].startswith("CLM*"))
    claim_id = parts[claim_start].split("*")[1]
    set_element(parts, "SV1*", 3, "QQ", nth=1)  # SV103, unit of measure
    assert answer(join(parts)) == [
        "AK1*HC*1*005010X222A2",
        "AK2*837*0001*005010X222A2",
        f"IK3*SV1*{position_in_set(parts, line)}*2400*8",
        f"CTX*CLM01:{claim_id}",
        "IK4*3**7",
        "IK5*R*5",
        "AK9*R*1*1*0",
    ]


def test_element_error_outside_a_claim_has_no_business_unit():
    parts = claims(2)
    set_element(parts, "NM1*85", 2, "Q")
    position = position_in_set(parts, index_of(parts, "NM1*85"))
    assert answer(join(parts))[2:5] == [
        f"IK3*NM1*{position}*2010AA*8",
        "IK4*2**7",
        "IK5*R*5",
    ]


def test_errors_in_one_segment_share_an_ik3():
    parts = claims(2)
    set_element(parts, "NM1*85", 2, "Q")
    set_element(parts, "NM1*85", 8, "ZQ")
    found = answer(join(parts))
    assert [s for s in found if s.startswith("IK3")] == [
        f"IK3*NM1*{position_in_set(parts, index_of(parts, 'NM1*85'))}*2010AA*8"
    ]
    assert [s for s in found if s.startswith("IK4")] == ["IK4*2**7", "IK4*8**7"]


def test_missing_required_segment():
    parts = claims(2)
    n3 = index_of(parts, "N3*")
    del parts[n3]
    fix_se_count(parts)
    assert answer(join(parts))[2:4] == [
        f"IK3*N3*{position_in_set(parts, n3)}*2010AA*3",
        "IK5*R*5",
    ]


def test_unknown_segment():
    parts = claims(2)
    bht = index_of(parts, "BHT*")
    parts.insert(bht + 1, "ZZZ*1")
    fix_se_count(parts)
    assert answer(join(parts))[2:4] == [
        f"IK3*ZZZ*{position_in_set(parts, bht + 1)}**1",
        "IK5*R*5",
    ]


def test_spanning_rule_rejects_without_an_ik3():
    parts = claims(2)
    set_element(
        parts, "CLM*", 2, "9999.99"
    )  # the claim total no longer matches its lines
    assert answer(join(parts))[1:4] == [
        "AK2*837*0001*005010X222A2",
        "IK5*R*I5",
        "AK9*R*1*1*0",
    ]


@pytest.mark.parametrize(
    "edit, code",
    [
        (lambda p: set_element(p, "SE*", 1, "5"), "4"),
        (lambda p: set_element(p, "SE*", 2, "0009"), "3"),
        (lambda p: p.__delitem__(index_of(p, "SE*")), "2"),
        (lambda p: set_element(p, "ST*", 1, "820"), "1"),
        (lambda p: set_element(p, "ST*", 3, "005010X999"), "I6"),
    ],
    ids=["se-count", "se-control", "no-se", "unsupported-set", "unsupported-version"],
)
def test_set_level_errors(edit, code):
    parts = claims(2)
    edit(parts)
    found = answer(join(parts))
    assert [s for s in found if s.startswith("IK5")] == [f"IK5*R*{code}"]
    assert found[-1] == "AK9*R*1*1*0"


def two_sets(bad_second: bool = True, same_control: bool = False) -> List[str]:
    first = claims(2)
    second = segments(generate_837p(seed=2, claims=2))
    body = second[index_of(second, "ST*") : index_of(second, "SE*") + 1]
    if not same_control:
        body[0] = body[0].replace("*0001*", "*0002*")
        body[-1] = body[-1].replace("*0001", "*0002")
    if bad_second:
        set_element(body, "NM1*85", 2, "Q")
    ge = index_of(first, "GE*")
    parts = first[:ge] + body + first[ge:]
    set_element(parts, "GE*", 1, "2")
    return parts


def test_partly_accepted_group():
    found = answer(join(two_sets()))
    assert [s for s in found if s.startswith(("AK2", "IK5"))] == [
        "AK2*837*0001*005010X222A2",
        "IK5*A",
        "AK2*837*0002*005010X222A2",
        "IK5*R*5",
    ]
    assert found[-1] == "AK9*P*2*2*1"


def test_report_accepted_sets_false():
    found = answer(join(two_sets()), report_accepted_sets=False)
    assert [s for s in found if s.startswith("AK2")] == ["AK2*837*0002*005010X222A2"]
    assert found[-1] == "AK9*P*2*2*1"


def test_duplicate_control_numbers():
    found = answer(join(two_sets(bad_second=False, same_control=True)))
    assert [s for s in found if s.startswith("IK5")] == ["IK5*R*23", "IK5*R*23"]
    assert found[-1] == "AK9*R*2*2*0"


@pytest.mark.parametrize(
    "edit, ak9",
    [
        (lambda p: p.__delitem__(index_of(p, "GE*")), "AK9*R*1*1*0*3"),
        (lambda p: set_element(p, "GE*", 2, "77"), "AK9*R*1*1*0*4"),
        (lambda p: set_element(p, "GE*", 1, "3"), "AK9*R*3*1*0*5"),
    ],
    ids=["no-ge", "ge-control", "ge-count"],
)
def test_group_envelope_errors(edit, ak9):
    parts = claims(2)
    edit(parts)
    found = answer(join(parts))
    assert found[-1] == ak9
    # the set itself was read and is reported as it was found
    assert "IK5*A" in found


@pytest.mark.parametrize(
    "edit, note",
    [
        (lambda p: None, "A*000"),
        (lambda p: set_element(p, "IEA*", 2, "000000002"), "R*001"),
        (lambda p: set_element(p, "IEA*", 1, "2"), "R*021"),
        (lambda p: p.__delitem__(index_of(p, "IEA*")), "R*023"),
        (lambda p: p.__delitem__(index_of(p, "GE*")), "R*024"),
        (lambda p: set_element(p, "ISA*", 12, "00401"), "R*017"),
        (lambda p: set_element(p, "ISA*", 9, "261340"), "R*014"),
    ],
    ids=["sound", "001", "021", "023", "024", "017", "014"],
)
def test_ta1_note_codes(edit, note):
    parts = claims(2)
    edit(parts)
    found = ta1(join(parts))
    assert found.endswith(note)
    # TA101 to TA103 copy ISA13, ISA09 and ISA10 when they are valid
    assert found.startswith("TA1*000000001*")


def test_ta1_reply_is_its_own_interchange():
    reply = segments(
        acknowledge_ta1(join(claims(1)), created=WHEN, interchange_control_number="7")
    )
    assert [s[:3] for s in reply] == ["ISA", "TA1", "IEA"]
    assert reply[-1] == "IEA*0*000000007"


def test_rejected_values_are_never_copied():
    marker = "MARKERSECRETVALUE" * 4  # 68 characters, too long for NM103
    parts = claims(2)
    set_element(parts, "NM1*IL", 3, marker)
    set_element(parts, "SV1*", 3, "QZ")
    reply = acknowledge_999(join(parts), created=WHEN)
    assert "MARKERSECRET" not in reply
    assert "QZ" not in reply
    assert "*5~" in reply.replace("\n", "")  # IK403 5: too long


def test_value_that_cannot_be_written_back_is_left_out():
    # A sender using | as the element separator may put * in a claim's CLM01;
    # the reply uses * as its separator, so that CLM01 cannot go in a CTX.
    parts = [s.replace("*", "|") for s in claims(2)]
    i = index_of(parts, "CLM|")
    fields = parts[i].split("|")
    fields[1] = "PCN*7"
    parts[i] = "|".join(fields)
    set_element_pipe = index_of(parts, "SV1|")
    sv1 = parts[set_element_pipe].split("|")
    sv1[3] = "QQ"
    parts[set_element_pipe] = "|".join(sv1)
    found = answer(join(parts))
    assert not any(s.startswith("CTX") for s in found)
    assert any(s.startswith("IK3*SV1*") for s in found)


def test_not_x12():
    with pytest.raises(ValueError):
        acknowledge_999("this is not an interchange")


def test_paths_refused(tmp_path):
    path = tmp_path / "claims.837"
    path.write_text(generate_837p(seed=1, claims=1))
    with pytest.raises(ValueError):
        acknowledge_999(str(path), allow_paths=False)
    with pytest.raises(ValueError):
        acknowledge_ta1(str(path), allow_paths=False)
    assert "IK5*A" in acknowledge_999(str(path))


def marker_variants():
    """Every element of every segment between ST and SE, replaced in turn."""
    parts = claims(2)
    start, end = index_of(parts, "ST*"), index_of(parts, "SE*")
    for i in range(start + 1, end):
        for element in range(1, len(parts[i].split("*"))):
            variant = list(parts)
            fields = variant[i].split("*")
            fields[element] = f"MRK{i:03d}{element:02d}Z"
            variant[i] = "*".join(fields)
            yield f"{parts[i].split('*')[0]}{element:02d}@{i}", variant


@pytest.mark.parametrize(
    "name, variant",
    list(marker_variants()),
    ids=lambda v: v if isinstance(v, str) else "",
)
def test_marker_in_any_element_is_never_echoed(name, variant):
    """The 999 and TA1 are written for any element value, and never quote it."""
    received = join(variant)
    reply = acknowledge_999(received, created=WHEN) + acknowledge_ta1(
        received, created=WHEN
    )
    assert "MRK" not in reply
    with X12ModelReader(acknowledge_999(received, created=WHEN)) as reader:
        assert len(list(reader.models())) == 1


def test_claim_id_in_error_is_not_echoed_in_any_ctx():
    parts = claims(2)
    long_id = "PCNTOOLONG" + "9" * 30  # 40 characters, over CLM01's 38
    set_element(parts, "CLM*", 1, long_id)
    set_element(parts, "SV1*", 3, "QQ")  # a second error in the same claim
    reply = acknowledge_999(join(parts), created=WHEN)
    assert "PCNTOOLONG" not in reply
    assert "CTX" not in reply
    assert "IK3*CLM*" in reply and "IK3*SV1*" in reply


def test_too_many_elements():
    parts = claims(2)
    n4 = index_of(parts, "N4*")
    parts[n4] += "*X*Y*Z*W*V*U"
    found = answer(join(parts))
    position = position_in_set(parts, n4)
    # the first element past the last one N4 has
    first_extra = len([f for f in N4Segment.model_fields if f != "delimiters"])
    assert found[2] == f"IK3*N4*{position}*2010AA*8"
    assert found[3] == f"IK4*{first_extra}**3"


@pytest.mark.parametrize(
    "edit, note",
    [
        (lambda p: set_element(p, "ISA*", 10, "2561"), "R*015"),
        (lambda p: set_element(p, "ISA*", 14, "2"), "R*019"),
        (lambda p: set_element(p, "ISA*", 15, "X"), "R*020"),
        (lambda p: p.insert(index_of(p, "GS*"), "ST*837*0009*005010X222A2"), "R*024"),
        (lambda p: p.append("GS*HC*A*B*20260101*1200*9*X*005010X222A2"), "R*024"),
    ],
    ids=["015", "019", "020", "st-outside-group", "after-iea"],
)
def test_more_ta1_note_codes(edit, note):
    parts = claims(1)
    edit(parts)
    assert ta1(join(parts)).endswith(note)


def test_bad_isa13_is_reported_and_not_copied():
    parts = claims(1)
    isa = parts[0].split("*")
    isa[13] = "00000000Q"
    parts[0] = "*".join(isa)
    assert ta1(join(parts)) == "TA1*000000000*260101*1200*R*018"
