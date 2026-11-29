"""
271 (005010X279A1) additional benefit information: segment III in loops 2115C
(subscriber) and 2115D (dependent).

In loops 2110C and 2110D the structure is: EB, then its HSD, REF, DTP, AAA and
MSG segments, then any number of III segments (loop 2115, each loop being a
single III segment), then the optional LS*2120 / LE*2120 envelope around the
benefit related entity loops (2120). The library's own models for 2110 hold
the LS, loops 2120 and LE at the 2110 level, after the 2115 loops, and the
control cases below show that arrangement parses today.

No LS or LE belongs to a 2115 loop, so a III segment must parse without
either, and the III segments must be kept in order. These tests do not assert
any ordering beyond "III segments come before the LS of the same EB", which is
the order the model itself assumes. Inputs are built inline.
"""

import pytest

from x12sdk.io import X12ModelReader

ISA = (
    "ISA*00*          *00*          *ZZ*SENDERID       *ZZ*RECEIVERID     "
    "*260101*1200*^*00501*000000001*0*T*:~"
)
GS = "GS*HB*SENDERID*RECEIVERID*20260101*1200*1*X*005010X279A1~"
PAYER = ["HL*1**20*1", "NM1*PR*2*EXAMPLE PAYER*****PI*99999"]
PROVIDER = ["HL*2*1*21*1", "NM1*1P*2*EXAMPLE CLINIC*****XX*1234567893"]
SUBSCRIBER = ["HL*3*2*22*{}", "NM1*IL*1*DOE*JANE****MI*MEMBER001"]
DEPENDENT = ["HL*4*3*23*0", "NM1*03*1*DOE*JOHN"]
EB = "EB*1**30"
BLOCK_2120 = ["LS*2120", "NM1*P3*1*ROE*RICHARD****SV*PROV001", "LE*2120"]


def iii(code: str) -> str:
    return f"III*ZZ*{code}"


def text_for(level: str, detail: list) -> tuple:
    """A 271 whose detail belongs to the subscriber (C) or a dependent (D)."""
    if level == "C":
        member = [s.format("0") for s in SUBSCRIBER] + detail
    else:
        member = [s.format("1") for s in SUBSCRIBER] + DEPENDENT + detail
    segs = [
        "ST*271*0001*005010X279A1",
        "BHT*0022*11*10001234*20260101*1200",
        *PAYER,
        *PROVIDER,
        *member,
    ]
    segs.append(f"SE*{len(segs) + 1}*0001")
    text = ISA + GS + "~".join(segs) + "~GE*1*1~IEA*1*000000001~"
    return text, segs


def eligibility_loop(model, level: str):
    """The list of 2110C or 2110D loops of the only patient in the file."""
    c = model.loop_2000a[0].loop_2000b[0].loop_2000c[0]
    if level == "C":
        return c.loop_2100c.loop_2110c
    return c.loop_2000d[0].loop_2100d.loop_2110d


def iii_loops(loop, level: str):
    return (loop.loop_2115c if level == "C" else loop.loop_2115d) or []


def check(level: str, detail: list):
    """Parse, return the 2110 loops, and check the round trip."""
    text, segs = text_for(level, detail)
    with X12ModelReader(text) as reader:
        models = list(reader.models())
    assert len(models) == 1
    out = models[0].x12(use_new_lines=False).replace("\n", "")
    start = out.index("ST*")
    end = out.index("~", out.index("SE*", start)) + 1
    assert out[start:end].rstrip("~").split("~") == segs
    return eligibility_loop(models[0], level)


def codes(loop, level: str) -> list:
    return [x.iii_segment.industry_code for x in iii_loops(loop, level)]


LEVELS = pytest.mark.parametrize("level", ["C", "D"])


@LEVELS
def test_271_eb_with_ls_2120_block_and_no_iii_control(level):
    loops = check(level, [EB, *BLOCK_2120])
    assert len(loops) == 1
    assert codes(loops[0], level) == []


@LEVELS
def test_271_single_iii_after_eb(level):
    loops = check(level, [EB, iii("21")])
    assert codes(loops[0], level) == ["21"]


@LEVELS
def test_271_several_iii_after_eb_keep_order(level):
    loops = check(level, [EB, iii("21"), iii("22"), iii("23")])
    assert codes(loops[0], level) == ["21", "22", "23"]


@LEVELS
def test_271_iii_then_ls_2120_block(level):
    """III segments followed by the LS*2120 envelope of the same EB."""
    loops = check(level, [EB, iii("21"), iii("22"), *BLOCK_2120])
    assert codes(loops[0], level) == ["21", "22"]
    suffix = level.lower()
    blocks = getattr(loops[0], f"ls_loop_2120{suffix}") or []
    entities = [e for b in blocks for e in getattr(b, f"loop_2120{suffix}") or []]
    assert [e.nm1_segment.name_last_or_organization_name for e in entities] == ["ROE"]


@LEVELS
def test_271_iii_after_the_other_eb_segments(level):
    """The EB's own MSG and DTP segments precede its III segments."""
    detail = [EB, "DTP*291*D8*20260101", "MSG*EXAMPLE TEXT", iii("21")]
    loops = check(level, detail)
    assert codes(loops[0], level) == ["21"]


@LEVELS
def test_271_iii_belongs_to_its_own_eb(level):
    """The first EB has no III, the second has one, the third has two."""
    detail = [EB, "EB*1**33", iii("21"), "EB*1**35", iii("22"), iii("23")]
    loops = check(level, detail)
    assert [codes(x, level) for x in loops] == [[], ["21"], ["22", "23"]]


@LEVELS
def test_271_iii_on_an_eb_followed_by_an_eb_with_a_2120_block(level):
    detail = [EB, iii("21"), "EB*1**33", *BLOCK_2120]
    loops = check(level, detail)
    assert [codes(x, level) for x in loops] == [["21"], []]
