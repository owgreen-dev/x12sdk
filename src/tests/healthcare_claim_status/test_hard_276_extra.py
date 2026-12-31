"""
test_hard_276_extra.py

Arrangements of claim status loops in the 276 request and the 277 response
(005010X212): several service providers each with subscribers, a subscriber
plus a dependent, claims with 1, 2 and 3 service lines at the subscriber and
dependent levels, a service line followed by another claim in the same patient
loop, and a subscriber flagged as having a child (HL04 = 1) with no dependent
following. Every input is built inline from invented values; the SE count is
computed from the segments built. Each case must parse, keep every segment
under the loop it was written in, and write back the same segments.
"""

from decimal import Decimal
from typing import List, Optional

import pytest

from x12sdk.io import X12ModelReader

ISA = (
    "ISA*00*          *00*          *ZZ*SENDERID       *ZZ*RECEIVERID     "
    "*260101*1200*^*00501*000000001*0*T*:"
)

# kind -> (group code, BHT segment, service line suffix of the model attribute names)
KINDS = {
    "276": ("HR", "BHT*0010*13*REQ276001*20260101*1200", "2210"),
    "277": ("HN", "BHT*0010*08*RSP277001*20260101*1200", "2220"),
}


class Sub:
    """One subscriber: claims are lists of service line counts.

    `child` is the HL04 code (1 when a dependent follows or is flagged);
    `dependent` is None or the claims of the dependent.
    """

    def __init__(
        self,
        claims: List[int],
        dependent: Optional[List[int]] = None,
        child: Optional[int] = None,
    ):
        self.claims = claims
        self.dependent = dependent
        self.child = child if child is not None else (1 if dependent is not None else 0)


def _claim(kind: str, tag: str, lines: int) -> List[str]:
    """A claim with `lines` service lines; charge and date are unique per line."""
    if kind == "276":
        segs = [f"TRN*1*CLM{tag}", f"REF*EJ*ACCT{tag}"]
    else:
        segs = [f"TRN*2*CLM{tag}", "STC*P3:317*20260101**100.00", f"REF*EJ*ACCT{tag}"]
    for i in range(1, lines + 1):
        segs.append(f"SVC*HC:9920{i}*{tag[:-1]}{i}.00*0.00****1.00")
        if kind == "277":
            segs.append("STC*F2:88:QC*20260101")
        segs.append(f"DTP*472*D8*2026010{i}")
    return segs


def build(kind: str, providers: List[List[Sub]]) -> str:
    """Builds a complete interchange; each provider is a list of subscribers."""
    group, bht, _ = KINDS[kind]
    body = [
        bht,
        "HL*1**20*1",
        "NM1*PR*2*EXAMPLE PAYER*****PI*99999",
        "HL*2*1*21*1",
        "NM1*41*2*EXAMPLE CLEARINGHOUSE*****46*SUBMITTER1",
    ]
    hl = 2
    for p, subs in enumerate(providers, start=1):
        hl += 1
        provider_hl = hl
        body += [f"HL*{hl}*2*19*1", f"NM1*1P*2*EXAMPLE CLINIC {p}*****XX*1234567893"]
        for s, sub in enumerate(subs, start=1):
            hl += 1
            sub_hl = hl
            body.append(f"HL*{hl}*{provider_hl}*22*{sub.child}")
            if kind == "276":
                body.append("DMG*D8*19800101*F")
            body.append(f"NM1*IL*1*DOE*JANE{p}{s}****MI*MEMBER{p}{s}")
            for c, lines in enumerate(sub.claims, start=1):
                body += _claim(kind, f"{p}{s}{c}S", lines)
            if sub.dependent is not None:
                hl += 1
                body.append(f"HL*{hl}*{sub_hl}*23*0")
                if kind == "276":
                    body.append("DMG*D8*20150101*M")
                body.append(f"NM1*QC*1*DOE*JOHN{p}{s}")
                for c, lines in enumerate(sub.dependent, start=1):
                    body += _claim(kind, f"{p}{s}{c}D", lines)
    st = [f"ST*{kind}*0001*005010X212"] + body
    segments = [
        ISA,
        f"GS*{group}*SENDER*RECEIVER*20260101*1200*1*X*005010X212",
        *st,
        f"SE*{len(st) + 1}*0001",
        "GE*1*1",
        "IEA*1*000000001",
    ]
    return "".join(s + "~" for s in segments)


def parse(x12: str):
    with X12ModelReader(x12) as reader:
        models = list(reader.models())
    assert len(models) == 1
    return models[0], models[0].x12(use_new_lines=False)


def assert_round_trip(x12: str, output: str):
    """The model writes ST through SE only: compare with that span of the input."""
    segments = x12.rstrip("~").split("~")
    expected = "~".join(segments[2:-2])
    assert output.strip().replace("\n", "").rstrip("~") == expected


def _lines(kind: str, claim_loop, level: str) -> list:
    suffix = KINDS[kind][2]
    return getattr(claim_loop, f"loop_{suffix}{level}") or []


def assert_claim(kind: str, claim_loop, level: str, tag: str, lines: int):
    """The claim is the one written under `tag` and holds its own lines, in order."""
    assert claim_loop.trn_segment.reference_identification_1.endswith(f"CLM{tag}")
    found = _lines(kind, claim_loop, level)
    assert [s.svc_segment.line_item_charge_amount for s in found] == [
        Decimal(f"{tag[:-1]}{i}.00") for i in range(1, lines + 1)
    ]
    assert [str(s.dtp_segment.date_time_period) for s in found] == [
        f"2026-01-0{i}" for i in range(1, lines + 1)
    ]


def assert_model(kind: str, model, providers: List[List[Sub]]):
    """Walks the hierarchy and checks every claim and line against the spec."""
    payer = model.loop_2000a[0]
    receiver = payer.loop_2000b[0]
    assert len(receiver.loop_2000c) == len(providers)
    for p, (prov_loop, subs) in enumerate(zip(receiver.loop_2000c, providers), 1):
        assert len(prov_loop.loop_2000d) == len(subs)
        for s, (sub_loop, sub) in enumerate(zip(prov_loop.loop_2000d, subs), 1):
            claims = sub_loop.loop_2200d or []
            assert len(claims) == len(sub.claims)
            for c, (cl, lines) in enumerate(zip(claims, sub.claims), 1):
                assert_claim(kind, cl, "d", f"{p}{s}{c}S", lines)
            deps = sub_loop.loop_2000e or []
            if sub.dependent is None:
                assert deps == []
                continue
            assert len(deps) == 1
            dclaims = deps[0].loop_2200e or []
            assert len(dclaims) == len(sub.dependent)
            for c, (cl, lines) in enumerate(zip(dclaims, sub.dependent), 1):
                assert_claim(kind, cl, "e", f"{p}{s}{c}D", lines)


def check(kind: str, providers: List[List[Sub]]):
    x12 = build(kind, providers)
    model, output = parse(x12)
    assert_round_trip(x12, output)
    assert_model(kind, model, providers)


kinds = pytest.mark.parametrize("kind", ["276", "277"])


@kinds
@pytest.mark.parametrize("lines", [1, 2, 3])
def test_subscriber_claim_lines(kind, lines):
    check(kind, [[Sub([lines])]])


@kinds
@pytest.mark.parametrize("lines", [1, 2, 3])
def test_dependent_claim_lines(kind, lines):
    check(kind, [[Sub([], dependent=[lines])]])


@kinds
@pytest.mark.parametrize("lines", [1, 2, 3])
def test_subscriber_and_dependent_both_with_lines(kind, lines):
    check(kind, [[Sub([lines], dependent=[lines])]])


@kinds
def test_subscriber_and_dependent_with_different_line_counts(kind):
    check(kind, [[Sub([3], dependent=[1])]])


@kinds
def test_service_line_followed_by_second_claim_in_same_patient_loop(kind):
    """A claim's lines must stay with it when another claim follows."""
    check(kind, [[Sub([1, 0, 2, 3])]])


@kinds
def test_second_claim_after_lines_at_dependent_level(kind):
    check(kind, [[Sub([], dependent=[2, 1, 0])]])


@kinds
def test_several_subscribers_each_with_claims(kind):
    check(kind, [[Sub([1]), Sub([2, 1]), Sub([3])]])


@kinds
def test_several_service_providers_each_with_subscribers(kind):
    check(kind, [[Sub([1]), Sub([2])], [Sub([3])], [Sub([1, 2]), Sub([1])]])


@kinds
def test_providers_with_subscribers_and_dependents(kind):
    check(
        kind,
        [
            [Sub([1], dependent=[2]), Sub([2])],
            [Sub([3, 1], dependent=[1, 3])],
        ],
    )


@kinds
def test_dependent_then_new_subscriber_keeps_lines_apart(kind):
    check(kind, [[Sub([1], dependent=[2]), Sub([3], dependent=[1]), Sub([2])]])


@kinds
def test_subscriber_flagged_with_child_but_no_dependent_following(kind):
    """HL04 = 1 on the only subscriber, with claims and lines, and no dependent."""
    check(kind, [[Sub([2], child=1)]])


@kinds
def test_child_flagged_subscriber_without_dependent_between_others(kind):
    check(kind, [[Sub([1]), Sub([2], child=1), Sub([3])]])


@kinds
def test_child_flagged_subscriber_at_end_of_provider(kind):
    check(kind, [[Sub([1], child=1)], [Sub([2])]])


# Controls: the same arrangements with at most one service line per claim and
# no subscriber flagged as having a child while holding its own claim. These
# isolate the arrangement from the two behaviours under test above.


@kinds
def test_control_several_subscribers_single_line_claims(kind):
    check(kind, [[Sub([1]), Sub([1, 0, 1]), Sub([0, 1])]])


@kinds
def test_control_several_providers_single_line_claims(kind):
    check(kind, [[Sub([1]), Sub([1])], [Sub([0])], [Sub([1, 1]), Sub([1])]])


@kinds
def test_control_providers_with_dependents_single_line_claims(kind):
    check(kind, [[Sub([], dependent=[1, 1]), Sub([1])], [Sub([], dependent=[1])]])


@kinds
def test_child_flagged_subscriber_single_line_claim_no_dependent(kind):
    """Same as the HL04 = 1 cases above, with one line so only HL04 is in play."""
    check(kind, [[Sub([1], child=1)]])


@kinds
def test_child_flagged_subscriber_without_claims_no_dependent(kind):
    """HL04 = 1 with only a name: the next subscriber's claim must stay with it."""
    check(kind, [[Sub([], child=1), Sub([1])]])
