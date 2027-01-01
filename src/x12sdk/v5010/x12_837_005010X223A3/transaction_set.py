"""
transaction_set.py

Defines the Institutional Claims 837 005010X223A3 transaction set model.
"""

from typing import List

from pydantic import Field, model_validator

from x12sdk.access import ClaimSubmissionAccess
from x12sdk.models import X12SegmentGroup
from x12sdk.validators import validate_hl_linkage, validate_segment_count

from .loops import Footer, Header, Loop1000A, Loop1000B, Loop2000A


class HealthCareClaimInstitutional(ClaimSubmissionAccess, X12SegmentGroup):
    """
    The HealthCare Claim - Institutional transaction model (837)
    """

    _names_stray_segments = True

    header: Header
    loop_1000a: Loop1000A
    loop_1000b: Loop1000B
    loop_2000a: List[Loop2000A] = Field(min_length=1)
    footer: Footer

    _validate_segment_count = model_validator(mode="after")(validate_segment_count)
    _validate_hl_linkage = model_validator(mode="after")(validate_hl_linkage)
