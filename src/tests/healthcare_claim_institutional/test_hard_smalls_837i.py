"""
Claim-level provider loops 2310A to 2310F of the 5010 institutional claim
(005010X223A3): attending (NM1*71), operating (NM1*72), other operating
(NM1*ZZ), rendering (NM1*82), service facility (NM1*77) and referring
(NM1*DN), and the NM1*P3 segment.

Every loop is optional, so a claim with none, any one, or all of them in loop
order must parse, keep each segment and serialize back to the same segments.
Each case's inputs are built inline. Repeat maxima (one occurrence of each
loop per claim, up to three or four REF segments) rest on public structure
listings that were not independently verified, so a repeat is only asserted
to be rejected with a validation error, never with a raw exception.
"""

import pytest
from pydantic import ValidationError

from x12sdk.io import X12ModelReader
from x12sdk.parsing import X12ParseException

ISA = (
    "ISA*00*          *00*          *ZZ*SENDERID       *ZZ*RECEIVERID     "
    "*260101*1200*^*00501*000000001*0*T*:~"
)
GS = "GS*HC*SENDERID*RECEIVERID*20260101*1200*1*X*005010X223A3~"
HEAD = [
    "ST*837*0001*005010X223A3",
    "BHT*0019*00*0123*20260101*1200*CH",
    "NM1*41*2*EXAMPLE SUBMITTER*****46*SUB001",
    "PER*IC*JANE DOE*TE*5555550100",
    "NM1*40*2*EXAMPLE RECEIVER*****46*REC001",
    "HL*1**20*1",
    "PRV*BI*PXC*203BA0200N",
    "NM1*85*2*EXAMPLE HOSPITAL*****XX*1234567893",
    "N3*1 MAIN STREET",
    "N4*SPRINGFIELD*PA*17111",
    "REF*EI*123456789",
    "HL*2*1*22*0",
    "SBR*P*18*******MB",
    "NM1*IL*1*DOE*JANE****MI*MEMBER001",
    "N3*2 OAK STREET",
    "N4*SPRINGFIELD*PA*17111",
    "DMG*D8*19700101*F",
    "NM1*PR*2*EXAMPLE PAYER*****PI*PAYER001",
    "CLM*CLAIM001*100***11:A:1*Y*A*Y*Y",
    "DTP*434*D8*20260101",
    "CL1*1**01",
    "HI*BK:3669",
]
LINE = ["LX*1", "SV2*0305*HC:85025*100*UN*1"]
NPI = "****XX*1234567893"

ATTENDING = "NM1*71*1*ROE*RICHARD" + NPI
OPERATING = "NM1*72*1*POE*PAULA" + NPI
OTHER = "NM1*ZZ*1*LOE*LARRY" + NPI
RENDERING = "NM1*82*1*MOE*MARY" + NPI
FACILITY = [
    "NM1*77*2*EXAMPLE CLINIC*****XX*1234567893",
    "N3*3 ELM STREET",
    "N4*SPRINGFIELD*PA*17111",
]
REFERRING = "NM1*DN*1*NOE*NORA" + NPI


def interchange(claim_providers: list) -> tuple:
    """Return the interchange text and the ST..SE segment list."""
    segs = HEAD + claim_providers + LINE
    segs.append(f"SE*{len(segs) + 1}*0001")
    text = ISA + GS + "~".join(segs) + "~GE*1*1~IEA*1*000000001~"
    return text, segs


def parse(text: str):
    with X12ModelReader(text) as reader:
        return list(reader.models())


def assert_round_trip(claim_providers: list):
    """Parse, check one model came back, and that serializing gives the same segments."""
    text, segs = interchange(claim_providers)
    models = parse(text)
    assert len(models) == 1
    out = models[0].x12(use_new_lines=False).replace("\n", "")
    start = out.index("ST*")
    end = out.index("~", out.index("SE*", start)) + 1
    assert out[start:end].rstrip("~").split("~") == segs
    return models[0]


def claim(model):
    return model.loop_2000a[0].loop_2000b[0].loop_2300[0]


# Presence and absence


def test_837i_no_claim_provider_loops_control():
    model = assert_round_trip([])
    for name in ("a", "b", "c", "d", "e", "f"):
        assert getattr(claim(model), f"loop_2310{name}") is None


@pytest.mark.parametrize(
    "name, segments",
    [
        ("a", [ATTENDING]),
        ("b", [OPERATING]),
        ("c", [OTHER]),
        ("d", [RENDERING]),
        ("e", FACILITY),
        ("f", [REFERRING]),
    ],
)
def test_837i_single_provider_loop_is_kept(name, segments):
    model = assert_round_trip(segments)
    assert getattr(claim(model), f"loop_2310{name}") is not None
    for other in {"a", "b", "c", "d", "e", "f"} - {name}:
        assert getattr(claim(model), f"loop_2310{other}") is None


def test_837i_all_six_provider_loops_in_loop_order():
    model = assert_round_trip(
        [ATTENDING, OPERATING, OTHER, RENDERING, *FACILITY, REFERRING]
    )
    for name in ("a", "b", "c", "d", "e", "f"):
        assert getattr(claim(model), f"loop_2310{name}") is not None


@pytest.mark.parametrize(
    "segments",
    [
        [ATTENDING, REFERRING],
        [OPERATING, REFERRING],
        [*FACILITY, REFERRING],
        [RENDERING, *FACILITY],
    ],
)
def test_837i_provider_loop_pairs_with_a_gap_between_them(segments):
    assert_round_trip(segments)


# Reference segments inside each provider loop

REF_QUALIFIERS = {
    "a": ("0B", "1G", "G2", "LU"),
    "b": ("0B", "1G", "G2", "LU"),
    "c": ("0B", "1G", "G2", "LU"),
    "d": ("0B", "1G", "G2", "LU"),
    "f": ("0B", "1G"),
}
NAME_SEGMENT = {
    "a": ATTENDING,
    "b": OPERATING,
    "c": OTHER,
    "d": RENDERING,
    "f": REFERRING,
}


@pytest.mark.parametrize(
    "name, qualifier",
    [
        (n, q)
        for n, qs in REF_QUALIFIERS.items()
        for q in qs
        if n != "d"  # 2310D has its own failing test below
    ],
)
def test_837i_provider_loop_accepts_its_reference_qualifier(name, qualifier):
    assert_round_trip([NAME_SEGMENT[name], f"REF*{qualifier}*ID001"])


@pytest.mark.parametrize("qualifier", ["0B", "G2", "LU"])
def test_837i_service_facility_accepts_its_reference_qualifier(qualifier):
    assert_round_trip([*FACILITY, f"REF*{qualifier}*ID001"])


@pytest.mark.parametrize("qualifier", REF_QUALIFIERS["d"])
def test_837i_rendering_provider_accepts_a_reference_segment(qualifier):
    """
    Loop 2310D (rendering provider) may carry REF segments, and the loop's
    reference qualifiers are the same as the sibling provider loops 2310A to
    2310C. The REF segment of this loop is validated as an NM1 segment, so a
    well-formed REF is rejected for missing NM1 elements.
    """
    model = assert_round_trip([RENDERING, f"REF*{qualifier}*ID001"])
    refs = claim(model).loop_2310d.ref_segment
    assert [r.reference_identification_qualifier for r in refs] == [qualifier]


def test_837i_rendering_provider_two_reference_segments():
    model = assert_round_trip([RENDERING, "REF*0B*ID001", "REF*1G*ID002"])
    assert len(claim(model).loop_2310d.ref_segment) == 2


def test_837i_referring_provider_three_references_control():
    assert_round_trip([REFERRING, "REF*0B*ID001", "REF*1G*ID002", "REF*0B*ID003"])


# Repeats of a whole provider loop


@pytest.mark.parametrize(
    "first, second",
    [
        (ATTENDING, "NM1*71*1*ROE2*RICHARD" + NPI),
        (OPERATING, "NM1*72*1*POE2*PAULA" + NPI),
        (OTHER, "NM1*ZZ*1*LOE2*LARRY" + NPI),
        (RENDERING, "NM1*82*1*MOE2*MARY" + NPI),
        (REFERRING, "NM1*DN*1*NOE2*NORA" + NPI),
    ],
)
def test_837i_repeated_provider_loop_is_a_validation_error_not_a_raw_exception(
    first, second
):
    """A second occurrence of a loop that occurs once per claim must be
    rejected with a ValidationError (regression guard: this holds today)."""
    text, _ = interchange([first, second])
    with pytest.raises(ValidationError):
        parse(text)


# Operating physician without an identification code


@pytest.mark.parametrize(
    "segment",
    ["NM1*72*1*POE*PAULA", "NM1*72*1*POE*PAULA" + NPI],
    ids=["without_nm108_nm109", "with_identification"],
)
def test_837i_operating_physician_identification_is_optional(segment):
    """
    Decision: the operating physician loop (2310B) declares NM108 and NM109
    optional, like the attending, other operating, rendering, service
    facility and referring loops. NM1*72 with or without the identification
    parses, is kept and serializes back byte for byte.
    """
    model = assert_round_trip([segment])
    assert claim(model).loop_2310b is not None


# NM1*P3


@pytest.mark.parametrize(
    "before",
    [[], [ATTENDING], [REFERRING]],
    ids=["alone", "after_attending", "after_referring"],
)
def test_837i_nm1_p3_gives_a_clear_error_naming_the_segment(before):
    """
    Decision: the institutional claim has no loop for NM1*P3, and it must not
    be dropped silently or reported as a count mismatch or raw exception.
    The library raises a ValidationError or X12ParseException whose message
    names the segment (NM1) and its qualifier (P3).
    """
    text, _ = interchange([*before, "NM1*P3*1*NOE*NORA" + NPI])
    with pytest.raises((ValidationError, X12ParseException)) as caught:
        parse(text)
    message = str(caught.value)
    assert "NM1" in message
    assert "P3" in message
    assert "SE segment count" not in message
