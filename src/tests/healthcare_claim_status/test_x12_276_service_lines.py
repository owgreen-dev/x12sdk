"""
test_x12_276_service_lines.py

A 276 claim status tracking loop may carry any number of service lines (SVC
with its DTP). Every input is built inline from invented values; the SE count
is computed from the segments built.
"""

from decimal import Decimal

import pytest

from x12sdk.io import X12ModelReader

ISA = (
    "ISA*00*          *00*          *ZZ*SENDERID       *ZZ*RECEIVERID     "
    "*260101*1200*^*00501*000000001*0*T*:"
)
HEAD = [
    "BHT*0010*13*REQ276001*20260101*1200",
    "HL*1**20*1",
    "NM1*PR*2*EXAMPLE PAYER*****PI*99999",
    "HL*2*1*21*1",
    "NM1*41*2*EXAMPLE CLEARINGHOUSE*****46*SUBMITTER1",
    "HL*3*2*19*1",
    "NM1*1P*2*EXAMPLE CLINIC*****XX*1234567893",
]
SUBSCRIBER = ["HL*4*3*22*{child}", "NM1*IL*1*DOE*JANE****MI*MEMBER001"]
DEPENDENT = ["HL*5*4*23*0", "DMG*D8*20150101*M", "NM1*QC*1*DOE*JOHN"]


def claim(n: int, lines: int) -> list:
    """One tracked claim with `lines` service lines; each DTP date is unique."""
    segs = [f"TRN*1*CLAIM{n:03d}", f"REF*EJ*ACCT{n:03d}"]
    for i in range(1, lines + 1):
        segs += [f"SVC*HC:9920{i}*{n}{i}.00*****1.00", f"DTP*472*D8*2026010{i}"]
    return segs


def build(body: list) -> str:
    """Wraps the transaction body; SE01 counts ST through SE."""
    st = ["ST*276*0001*005010X212"] + HEAD + body
    se = f"SE*{len(st) + 1}*0001"
    segments = [
        ISA,
        "GS*HR*SENDER*RECEIVER*20260101*1200*1*X*005010X212",
        *st,
        se,
        "GE*1*1",
        "IEA*1*000000001",
    ]
    return "".join(s + "~" for s in segments)


def subscriber(*claims: list, child: int = 0) -> list:
    return [SUBSCRIBER[0].format(child=child), SUBSCRIBER[1]] + [
        s for c in claims for s in c
    ]


def parse(x12: str):
    with X12ModelReader(x12) as reader:
        models = list(reader.models())
        assert len(models) == 1
        return models[0], models[0].x12(use_new_lines=False)


def patient(model):
    source = model.loop_2000a[0]
    return source.loop_2000b[0].loop_2000c[0].loop_2000d[0]


def lines_of(claim_loop, suffix: str):
    return getattr(claim_loop, f"loop_2210{suffix}") or []


def assert_lines(claim_loop, suffix: str, n: int, number: int = 1):
    """Checks count, order, own charge and own DTP of each service line."""
    found = lines_of(claim_loop, suffix)
    assert [s.svc_segment.line_item_charge_amount for s in found] == [
        Decimal(f"{number}{i}.00") for i in range(1, n + 1)
    ]
    assert [str(s.dtp_segment.date_time_period) for s in found] == [
        f"2026-01-0{i}" for i in range(1, n + 1)
    ]


def assert_round_trip(x12: str, output: str):
    """The model writes ST through SE only: compare with that span of the input."""
    segments = x12.rstrip("~").split("~")
    expected = "~".join(segments[2:-2])
    assert output.strip().replace("\n", "").rstrip("~") == expected


@pytest.mark.parametrize("lines", [1, 2, 3, 5])
def test_one_claim_with_service_lines(lines):
    x12 = build(subscriber(claim(1, lines)))
    model, output = parse(x12)
    assert_lines(patient(model).loop_2200d[0], "d", lines)
    assert_round_trip(x12, output)


@pytest.mark.parametrize("lines", [1, 2])
def test_two_claims_on_one_patient(lines):
    x12 = build(subscriber(claim(1, lines), claim(2, lines)))
    model, output = parse(x12)
    claims = patient(model).loop_2200d
    assert len(claims) == 2
    for number, c in enumerate(claims, start=1):
        assert_lines(c, "d", lines, number)
    assert_round_trip(x12, output)


@pytest.mark.parametrize("lines", [1, 2, 3])
def test_dependent_claim_with_service_lines(lines):
    x12 = build(subscriber(child=1) + DEPENDENT + claim(1, lines))
    model, output = parse(x12)
    dependent = patient(model).loop_2000e[0]
    assert_lines(dependent.loop_2200e[0], "e", lines)
    assert_round_trip(x12, output)


def test_claim_without_service_line():
    x12 = build(subscriber(claim(1, 0)))
    model, output = parse(x12)
    assert lines_of(patient(model).loop_2200d[0], "d") == []
    assert_round_trip(x12, output)


def test_claims_where_only_some_have_service_lines():
    x12 = build(subscriber(claim(1, 2), claim(2, 0), claim(3, 3), claim(4, 0)))
    model, output = parse(x12)
    claims = patient(model).loop_2200d
    assert [len(lines_of(c, "d")) for c in claims] == [2, 0, 3, 0]
    assert_lines(claims[0], "d", 2)
    assert_lines(claims[2], "d", 3, 3)
    assert_round_trip(x12, output)
