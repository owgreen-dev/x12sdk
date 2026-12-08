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

    @model_validator(mode="after")
    def validate_statuses_agree(self):
        """
        The group's verdict, the set verdicts and the counts must tell the
        same story, so a reader of AK901 alone is never told that rejected
        sets were accepted. (An AK2 control number may repeat: that is how a
        duplicate ST02 is reported, with IK5 code 23.)

        - IK5 ``A`` (accepted) lists no segment errors;
        - AK901 ``A`` or ``E`` has no rejected set (IK5 ``R``, ``M``, ``W`` or
          ``X``) and accepts every received set (AK904 = AK903);
        - AK901 ``R`` accepts none (AK904 = 0);
        - AK901 ``P`` accepts some, not all (0 < AK904 < AK903).
        """
        loops = self.loop_2000 or []
        for loop in loops:
            if loop.ik5_segment.transaction_set_acknowledgment_code == "A" and (
                loop.loop_2100
            ):
                raise ValueError("IK5 A (accepted) with segment errors (IK3)")

        ak9 = self.footer.ak9_segment
        verdict = ak9.functional_group_acknowledge_code
        received = int(ak9.number_of_received_transaction_sets)
        accepted = int(ak9.number_of_accepted_transaction_sets)
        rejected_sets = any(
            loop.ik5_segment.transaction_set_acknowledgment_code in ("R", "M", "W", "X")
            for loop in loops
        )
        if verdict in ("A", "E") and (rejected_sets or accepted != received):
            raise ValueError(
                f"AK901 {verdict} but not every set was accepted (IK5, AK904)"
            )
        if verdict == "R" and accepted != 0:
            raise ValueError("AK901 R (rejected) but AK904 counts accepted sets")
        if verdict == "P" and not 0 < accepted < received:
            raise ValueError("AK901 P (partially accepted) needs 0 < AK904 < AK903")
        return self
