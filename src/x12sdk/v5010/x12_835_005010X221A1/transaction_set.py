"""
transaction_set.py

Defines the Health Care Claims Payment 835 005010X221A1 transaction set model.
"""

from decimal import Decimal
from typing import List, Set

from pydantic import Field, model_validator

from x12sdk.access import RemittanceAccess
from x12sdk.models import X12SegmentGroup
from x12sdk.validators import validate_segment_count

from .loops import Footer, Header, Loop1000A, Loop1000B, Loop2000


class HealthCareClaimPayment(RemittanceAccess, X12SegmentGroup):
    """
    The Health Care Claim Payment/835 transaction
    """

    header: Header
    loop_1000a: Loop1000A
    loop_1000b: Loop1000B
    loop_2000: List[Loop2000] = Field(default_factory=list)
    footer: Footer

    _validate_segment_count = model_validator(mode="after")(validate_segment_count)

    @model_validator(mode="after")
    def validate_lx_header(self):
        """
        Validates that LX numbers within a transaction set are unique.
        """
        values = self.__dict__
        numbers: Set = set()
        for loop in values.get("loop_2000") or []:
            # LX01 is kept as text to preserve leading zeros; compare values
            n: int = int(loop.lx_segment.assigned_number)
            if n in numbers:
                raise ValueError(f"duplicate assigned_numbers {n}")
            numbers.add(n)

        return self

    @model_validator(mode="after")
    def validate_payment_total(self):
        """
        Transaction balancing: the total payment (BPR02) is the sum of the
        claim payments (CLP04) less the provider-level adjustments (PLB).
        Without this a paid claim could be removed and the file still pass.
        A notification with no payment (BPR01 H) is not checked.
        """
        bpr = self.header.bpr_segment
        if bpr.transaction_handling_code == "H":
            return self
        claims = sum(
            (
                claim.clp_segment.claim_payment_amount
                for line in self.loop_2000 or []
                for claim in line.loop_2100 or []
            ),
            Decimal("0.0"),
        )
        provider = Decimal("0.0")
        for plb in self.footer.plb_segment or []:
            for i in range(1, 7):
                amount = getattr(plb, f"provider_adjustment_amount_{i}", None)
                provider += amount if amount else Decimal("0.0")
        if claims - provider != bpr.total_actual_provider_payment_amount:
            raise ValueError(
                "Unable to balance the payment: the claim payments (CLP04) less "
                "the provider adjustments (PLB) do not equal the total (BPR02)"
            )
        return self
