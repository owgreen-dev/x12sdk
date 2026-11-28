"""
A 276 005010X212 service line (SVC) needs a claim status tracking number (TRN) before it.

A service line belongs to a claim loop, and a claim loop is opened by a TRN. An SVC that follows the patient name
loop with no TRN has no claim to belong to and is refused with a message that names both segments. The same file with
the TRN present parses.
"""

import pytest

from x12sdk.io import X12ModelReader

ISA = (
    "ISA*00*          *00*          *ZZ*SENDERID       *ZZ*RECEIVERID     "
    "*260101*1200*^*00501*000000001*0*T*:"
)
HEADER = [
    "ST*276*0001*005010X212",
    "BHT*0010*13*REQ276001*20260101*1200",
    "HL*1**20*1",
    "NM1*PR*2*EXAMPLE PAYER*****PI*99999",
    "HL*2*1*21*1",
    "NM1*41*2*EXAMPLE CLEARINGHOUSE*****46*SUBMITTER1",
    "HL*3*2*19*1",
    "NM1*1P*2*EXAMPLE CLINIC*****XX*1234567893",
    "HL*4*3*22*0",
    "DMG*D8*19800101*F",
    "NM1*IL*1*DOE*JANE****MI*MEMBER001",
]
CLAIM = ["TRN*1*CLM0001", "REF*EJ*ACCT0001"]
LINE = ["SVC*HC:99201*100.00*0.00****1.00", "DTP*472*D8*20260101"]


def interchange(body):
    st = HEADER + body
    segments = [
        ISA,
        "GS*HR*SENDER*RECEIVER*20260101*1200*1*X*005010X212",
        *st,
        f"SE*{len(st) + 1}*0001",
        "GE*1*1",
        "IEA*1*000000001",
    ]
    return "".join(s + "~" for s in segments)


def read(x12):
    with X12ModelReader(x12) as reader:
        return list(reader.models())


def test_control_service_line_after_a_claim_tracking_number_parses():
    models = read(interchange(CLAIM + LINE))
    assert len(models) == 1
    claim = (
        models[0].loop_2000a[0].loop_2000b[0].loop_2000c[0].loop_2000d[0].loop_2200d[0]
    )
    assert len(claim.loop_2210d) == 1


def test_service_line_with_no_claim_tracking_number_is_refused():
    with pytest.raises(ValueError, match="SVC") as excinfo:
        read(interchange(LINE))
    assert "TRN" in str(excinfo.value)
