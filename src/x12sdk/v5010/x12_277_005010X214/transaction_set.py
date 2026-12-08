"""
transaction_set.py

Defines the Health Care Claim Acknowledgment 277 005010X214 transaction set model (the 277CA).
"""

from typing import List

from pydantic import Field, model_validator

from x12sdk.models import X12SegmentGroup
from x12sdk.support import shown_code, shown_number
from x12sdk.validators import validate_hl_linkage, validate_segment_count

from .loops import Footer, Header, Loop2000A


def _accepted(loop) -> bool:
    """
    True when the loop's status segments accept the item (STC03 WQ). A loop
    whose statuses disagree (one WQ, one U) is refused: a reader taking the
    first status would see the opposite of one taking the last.
    """
    actions = {stc.action_code for stc in loop.stc_segment or []}
    if len(actions) > 1:
        raise ValueError("a loop's STC03 statuses disagree (both WQ and U)")
    return actions == {"WQ"}


class HealthCareClaimAcknowledgment(X12SegmentGroup):
    """
    The Health Care Claim Acknowledgment transaction model - 277CA

    It reports, for each claim in a claim transaction, whether the claim was accepted into adjudication or
    rejected at the front end.
    """

    header: Header
    loop_2000a: List[Loop2000A] = Field(min_length=1)
    footer: Footer

    _validate_segment_count = model_validator(mode="after")(validate_segment_count)
    _validate_hl_linkage = model_validator(mode="after")(validate_hl_linkage)

    @model_validator(mode="after")
    def validate_hierarchy_follows_status(self):
        """
        Billing provider levels follow a receiver only when its unit of work was accepted, and an HL04 of 1 or 0
        must match whether a child level follows.
        """
        for loop_2000a in self.loop_2000a:
            for loop_2000b in loop_2000a.loop_2000b:
                providers = loop_2000b.loop_2000c
                if providers and not _accepted(loop_2000b.loop_2200b):
                    raise ValueError(
                        "a rejected unit of work (2200B STC03 U) has billing provider levels"
                    )
                _check_child_code(loop_2000b.hl_segment, bool(providers))
                for loop_2000c in providers or []:
                    _check_child_code(
                        loop_2000c.hl_segment, bool(loop_2000c.loop_2000d)
                    )
                    # the statuses of each provider, claim and line agree too
                    if loop_2000c.loop_2200c is not None:
                        _accepted(loop_2000c.loop_2200c)
                    for patient in loop_2000c.loop_2000d or []:
                        for claim in patient.loop_2200d:
                            _accepted(claim)
                            for line in claim.loop_2220d or []:
                                _accepted(line)
        return self


def _check_child_code(hl_segment, has_children: bool) -> None:
    """Refuses an HL04 that says the opposite of what follows the level."""
    expected = "1" if has_children else "0"
    if hl_segment.hierarchical_child_code != expected:
        raise ValueError(
            f"HL {shown_number(hl_segment.hierarchical_id_number)} has HL04 "
            f"{shown_code(hl_segment.hierarchical_child_code)} but expected {expected}"
        )
