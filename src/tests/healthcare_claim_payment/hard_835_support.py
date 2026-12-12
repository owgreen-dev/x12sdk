"""
hard_835_support.py

Helpers for the 835 money-handling tests. Every sample is built inline from
invented data: `remittance` wraps claim segments in the interchange, group
and transaction envelope and computes the SE segment count, so a test lists
only the segments it is about.
"""

from decimal import Decimal
from typing import List, Optional, Sequence

from x12sdk.io import X12ModelReader

ISA = (
    "ISA*00*          *00*          *ZZ*SENDER         *ZZ*RECEIVER       "
    "*260101*1200*^*00501*000000001*0*T*:~"
)
GS = "GS*HP*SENDER*RECEIVER*20260101*1200*1*X*005010X221A1~"


def bpr(amount: str) -> str:
    """A check payment; the date is BPR16."""
    return f"BPR*I*{amount}*C*CHK************20260102"


def clp(
    charge: str,
    paid: str,
    patient_responsibility: Optional[str] = None,
    status: str = "1",
    claim_number: str = "DOEJANE1",
) -> str:
    pr = "" if patient_responsibility is None else patient_responsibility
    return f"CLP*{claim_number}*{status}*{charge}*{paid}*{pr}*12*PCN1"


PATIENT = "NM1*QC*1*DOE*JANE****MI*M123"


def claim(
    charge: str,
    paid: str,
    patient_responsibility: Optional[str] = None,
    cas: Sequence[str] = (),
    lines: Sequence[Sequence[str]] = (),
    status: str = "1",
    patient: str = PATIENT,
) -> List[str]:
    """One claim: CLP, claim-level CAS, the patient, then each line's segments."""
    out = [clp(charge, paid, patient_responsibility, status)]
    out.extend(cas)
    out.append(patient)
    for line in lines:
        out.extend(line)
    return out


def balanced_payment(
    claims: Sequence[Sequence[str]], footer: Sequence[str] = ()
) -> str:
    """
    The BPR02 that balances the transaction: the claim payments (CLP04) less
    the provider adjustments (PLB04, 06, ...), as the 835 requires.
    """
    total = Decimal("0")
    for segments in claims:
        for segment in segments:
            if segment.startswith("CLP*"):
                total += Decimal(segment.split("*")[4].strip())
    for segment in footer:
        elements = segment.split("*")
        for amount in elements[4::2]:
            if amount.strip():
                total -= Decimal(amount.strip())
    return str(total)


def remittance(
    payment: Optional[str],
    claims: Sequence[Sequence[str]],
    footer: Sequence[str] = (),
) -> str:
    """
    A complete interchange holding one 835; `payment` is BPR02, or None for the
    amount that balances the claims and provider adjustments.
    """
    if payment is None:
        payment = balanced_payment(claims, footer)
    body = [
        "ST*835*0001",
        bpr(payment),
        "TRN*1*TRACE1*1234567890",
        "N1*PR*PAYER ONE*XV*99999",
        "N3*1 MAIN ST",
        "N4*SPRINGFIELD*IL*62701",
        "N1*PE*PROVIDER ONE*XX*1234567893",
    ]
    for number, segments in enumerate(claims, start=1):
        body.append(f"LX*{number}")
        body.extend(segments)
    body.extend(footer)
    body.append(f"SE*{len(body) + 1}*0001")
    lines = [ISA, GS] + [f"{s}~" for s in body] + ["GE*1*1~", "IEA*1*000000001~"]
    return "\n".join(lines) + "\n"


def parse(text: str):
    """The first transaction model in `text`."""
    with X12ModelReader(text) as reader:
        return next(iter(reader.models()))


def segment(x12: str, name: str) -> List[str]:
    """The elements of the first `name` segment in serialised output."""
    for part in x12.split("~"):
        elements = part.strip().split("*")
        if elements[0] == name:
            return elements
    raise AssertionError(f"no {name} segment in output")
