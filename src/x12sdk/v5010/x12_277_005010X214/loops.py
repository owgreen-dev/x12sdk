"""
loops.py

Models the loops of the Health Care Claim Acknowledgment 277 005010X214 transaction set (the 277CA).

-- Header
    -- Loop 2000A (Information Source)
        -- Loop 2100A (Information Source Name)
        -- Loop 2200A (Information Source Trace, receipt and process dates)
        -- Loop 2000B (Information Receiver)
            -- Loop 2100B (Information Receiver Name)
            -- Loop 2200B (Information Receiver Trace, status of the unit of work, totals)
            -- Loop 2000C (Billing Provider)
                -- Loop 2100C (Billing Provider Name)
                -- Loop 2200C (Billing Provider Trace, status, totals)
                -- Loop 2000D (Patient)
                    -- Loop 2100D (Patient Name)
                    -- Loop 2200D (Claim Status Tracking, one per claim)
                        -- Loop 2220D (Service Line, for a rejected line)
-- Footer
"""

from typing import List, Optional

from pydantic import Field, model_validator

from x12sdk.models import X12SegmentGroup
from x12sdk.v5010.segments import SeSegment

from .segments import (
    AcknowledgmentAmtSegment,
    AcknowledgmentStcSegment,
    HeaderBhtSegment,
    HeaderStSegment,
    Loop2000AHlSegment,
    Loop2000BHlSegment,
    Loop2000CHlSegment,
    Loop2000DHlSegment,
    Loop2100ANm1Segment,
    Loop2100BNm1Segment,
    Loop2100CNm1Segment,
    Loop2100DNm1Segment,
    Loop2200ADtpSegment,
    Loop2200ATrnSegment,
    Loop2200BQtySegment,
    Loop2200BTrnSegment,
    Loop2200CQtySegment,
    Loop2200CRefSegment,
    Loop2200CTrnSegment,
    Loop2200DRefSegment,
    Loop2200DTrnSegment,
    Loop2220DRefSegment,
    Loop2220DStcSegment,
    Loop2220DSvcSegment,
    ServiceDateDtpSegment,
)


def _refuse_repeated(segments, field: str, segment_name: str) -> None:
    """
    Refuses two segments with the same qualifier in one loop.

    :param segments: The loop's segments of one type, or None.
    :param field: The qualifier field of the segment.
    :param segment_name: The segment name used in the error message.
    """
    seen = set()
    for segment in segments or []:
        qualifier = getattr(segment, field)
        qualifier = getattr(qualifier, "value", qualifier)
        if qualifier in seen:
            raise ValueError(f"{segment_name} {qualifier} appears more than once")
        seen.add(qualifier)


class Header(X12SegmentGroup):
    """
    Transaction Header Information
    """

    st_segment: HeaderStSegment
    bht_segment: HeaderBhtSegment


class Loop2220D(X12SegmentGroup):
    """
    Loop 2220D - Service Line. Sent for a rejected line that caused the claim to be rejected.
    """

    svc_segment: Loop2220DSvcSegment
    stc_segment: List[Loop2220DStcSegment] = Field(min_length=1)
    ref_segment: List[Loop2220DRefSegment] = Field(min_length=1, max_length=2)
    dtp_segment: Optional[ServiceDateDtpSegment] = None

    @model_validator(mode="after")
    def validate_references(self):
        """The line item control number (FJ) is required; no reference repeats."""
        _refuse_repeated(self.ref_segment, "reference_identification_qualifier", "REF")
        if not any(
            ref.reference_identification_qualifier == "FJ" for ref in self.ref_segment
        ):
            raise ValueError("REF FJ (line item control number) is required")
        return self


class Loop2200D(X12SegmentGroup):
    """
    Loop 2200D - Claim Status Tracking. One loop per claim.
    """

    trn_segment: Loop2200DTrnSegment
    stc_segment: List[AcknowledgmentStcSegment] = Field(min_length=1)
    ref_segment: Optional[List[Loop2200DRefSegment]] = Field(
        None, min_length=0, max_length=3
    )
    dtp_segment: ServiceDateDtpSegment
    loop_2220d: Optional[List[Loop2220D]] = Field(None, min_length=1)

    @model_validator(mode="after")
    def validate_references(self):
        """No claim reference repeats."""
        _refuse_repeated(self.ref_segment, "reference_identification_qualifier", "REF")
        return self


class Loop2100D(X12SegmentGroup):
    """
    Loop 2100D - Patient Name
    """

    nm1_segment: Loop2100DNm1Segment


class Loop2000D(X12SegmentGroup):
    """
    Loop 2000D - Patient
    """

    hl_segment: Loop2000DHlSegment
    loop_2100d: Loop2100D
    loop_2200d: List[Loop2200D] = Field(min_length=1)


class Loop2200C(X12SegmentGroup):
    """
    Loop 2200C - Billing Provider Trace, status and totals
    """

    trn_segment: Loop2200CTrnSegment
    stc_segment: Optional[List[AcknowledgmentStcSegment]] = Field(None, min_length=0)
    ref_segment: Optional[List[Loop2200CRefSegment]] = Field(
        None, min_length=0, max_length=3
    )
    qty_segment: Optional[List[Loop2200CQtySegment]] = Field(
        None, min_length=0, max_length=2
    )
    amt_segment: Optional[List[AcknowledgmentAmtSegment]] = Field(
        None, min_length=0, max_length=2
    )

    @model_validator(mode="after")
    def validate_totals(self):
        """No count or amount qualifier repeats."""
        _refuse_repeated(self.qty_segment, "quantity_qualifier", "QTY")
        _refuse_repeated(self.amt_segment, "amount_qualifier_code", "AMT")
        return self


class Loop2100C(X12SegmentGroup):
    """
    Loop 2100C - Billing Provider Name
    """

    nm1_segment: Loop2100CNm1Segment


class Loop2000C(X12SegmentGroup):
    """
    Loop 2000C - Billing Provider
    """

    hl_segment: Loop2000CHlSegment
    loop_2100c: Loop2100C
    loop_2200c: Optional[Loop2200C] = None
    loop_2000d: Optional[List[Loop2000D]] = Field(None, min_length=1)


class Loop2200B(X12SegmentGroup):
    """
    Loop 2200B - Information Receiver Trace, status of the unit of work and totals
    """

    trn_segment: Loop2200BTrnSegment
    stc_segment: List[AcknowledgmentStcSegment] = Field(min_length=1)
    qty_segment: Optional[List[Loop2200BQtySegment]] = Field(
        None, min_length=0, max_length=2
    )
    amt_segment: Optional[List[AcknowledgmentAmtSegment]] = Field(
        None, min_length=0, max_length=2
    )

    @model_validator(mode="after")
    def validate_totals(self):
        """No count or amount qualifier repeats."""
        _refuse_repeated(self.qty_segment, "quantity_qualifier", "QTY")
        _refuse_repeated(self.amt_segment, "amount_qualifier_code", "AMT")
        return self


class Loop2100B(X12SegmentGroup):
    """
    Loop 2100B - Information Receiver Name
    """

    nm1_segment: Loop2100BNm1Segment


class Loop2000B(X12SegmentGroup):
    """
    Loop 2000B - Information Receiver
    """

    hl_segment: Loop2000BHlSegment
    loop_2100b: Loop2100B
    loop_2200b: Loop2200B
    loop_2000c: Optional[List[Loop2000C]] = Field(None, min_length=1)


class Loop2200A(X12SegmentGroup):
    """
    Loop 2200A - Information Source Trace, with the receipt (050) and process (009) dates
    """

    trn_segment: Loop2200ATrnSegment
    dtp_segment: List[Loop2200ADtpSegment] = Field(min_length=2, max_length=2)

    @model_validator(mode="after")
    def validate_dates(self):
        """One receipt date and one process date."""
        _refuse_repeated(self.dtp_segment, "date_time_qualifier", "DTP")
        return self


class Loop2100A(X12SegmentGroup):
    """
    Loop 2100A - Information Source Name
    """

    nm1_segment: Loop2100ANm1Segment


class Loop2000A(X12SegmentGroup):
    """
    Loop 2000A - Information Source
    """

    hl_segment: Loop2000AHlSegment
    loop_2100a: Loop2100A
    loop_2200a: Loop2200A
    loop_2000b: List[Loop2000B] = Field(min_length=1)


class Footer(X12SegmentGroup):
    """
    Transaction Footer Information
    """

    se_segment: SeSegment
