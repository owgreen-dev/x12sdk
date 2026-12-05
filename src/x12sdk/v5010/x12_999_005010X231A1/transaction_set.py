"""
transaction_set.py

Defines the Implementation Acknowledgment 999 005010X231A1 transaction set model.
"""

from typing import List, Optional

from pydantic import model_validator

from x12sdk.models import X12SegmentGroup
from x12sdk.validators import validate_segment_count

from .loops import Footer, Header, Loop2000


class ImplementationAcknowledgment(X12SegmentGroup):
    """
    The Implementation Acknowledgment transaction model - 999

    A receiver's answer to one functional group: accepted, accepted with
    errors, partly accepted or rejected, and for each transaction set in it,
    where any errors are.
    """

    header: Header
    loop_2000: Optional[List[Loop2000]] = None
    footer: Footer

    _validate_segment_count = model_validator(mode="after")(validate_segment_count)

    @model_validator(mode="after")
    def validate_reported_sets(self):
        """
        AK2 loops can't outnumber the sets the group is said to have had.
        """
        reported = len(self.loop_2000 or [])
        received = int(self.footer.ak9_segment.number_of_received_transaction_sets)
        if reported > received:
            raise ValueError(
                f"{reported} AK2 loops for {received} received transaction sets (AK903)"
            )
        return self
