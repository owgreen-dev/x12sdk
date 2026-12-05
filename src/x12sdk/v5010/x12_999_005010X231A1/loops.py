"""
loops.py

Models the loops, or logical segment groupings, for the Implementation Acknowledgment 999 005010X231A1 transaction set.

A 999 answers one functional group. AK1 names the group; each 2000 loop
answers one transaction set in it, with a 2100 loop per segment in error and a
2110 loop per element in error inside that segment; AK9 gives the verdict on
the group.

-- Header (ST, AK1)
    -- Loop 2000 (Transaction Set Response Header: AK2 ... IK5)
        -- Loop 2100 (Error Identification: IK3, CTX)
            -- Loop 2110 (Implementation Data Element Note: IK4, CTX)
-- Footer (AK9, SE)
"""

from typing import List, Optional

from pydantic import Field

from x12sdk.models import X12SegmentGroup
from x12sdk.v5010.segments import (
    Ak1Segment,
    Ak2Segment,
    Ak9Segment,
    CtxSegment,
    Ik3Segment,
    Ik4Segment,
    Ik5Segment,
    SeSegment,
)

from .segments import HeaderStSegment


class Header(X12SegmentGroup):
    """
    Transaction Header Information
    """

    st_segment: HeaderStSegment
    ak1_segment: Ak1Segment


class Loop2110(X12SegmentGroup):
    """
    Implementation Data Element Note: one element in error
    """

    ik4_segment: Ik4Segment
    ctx_segment: Optional[List[CtxSegment]] = Field(None, max_length=10)


class Loop2100(X12SegmentGroup):
    """
    Error Identification: one segment in error

    CTX here is the situational rule behind the error (up to 9) and, after
    it, the business unit the error is in, such as the claim (at most 1).
    """

    ik3_segment: Ik3Segment
    ctx_segment: Optional[List[CtxSegment]] = Field(None, max_length=10)
    loop_2110: Optional[List[Loop2110]] = None


class Loop2000(X12SegmentGroup):
    """
    Transaction Set Response: the answer for one transaction set
    """

    ak2_segment: Ak2Segment
    loop_2100: Optional[List[Loop2100]] = None
    ik5_segment: Ik5Segment


class Footer(X12SegmentGroup):
    """
    Transaction Footer Information
    """

    ak9_segment: Ak9Segment
    se_segment: SeSegment
