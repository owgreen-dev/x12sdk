"""
segments.py

Specialized segment models for the Implementation Acknowledgment 999 005010X231A1 transaction.
"""

from typing import Literal

from x12sdk.v5010.segments import StSegment


class HeaderStSegment(StSegment):
    """
    Customized ST segment for the 999 transaction header

    Both releases of the implementation guide are read: 005010X231A1 and the
    original 005010X231, which receivers still write.
    """

    transaction_set_identifier_code: Literal["999"]
    implementation_convention_reference: Literal["005010X231A1", "005010X231"]
