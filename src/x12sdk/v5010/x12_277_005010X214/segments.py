"""
segments.py

Specialized segment models for the Health Care Claim Acknowledgment 277 005010X214 transaction (the 277CA).

Status codes in STC01, STC10 and STC11 (claim status category, claim status and entity identifier codes) come from
external code lists maintained outside X12. They are kept as written, with no list of values here: see the list
maintainer's publication for the codes and their meaning.
"""

import datetime
from decimal import Decimal
from enum import Enum
from typing import Literal, Optional, Union

from pydantic import Field

from x12sdk.v5010.segments import (
    AmtSegment,
    BhtSegment,
    DtpSegment,
    HlSegment,
    Nm1Segment,
    QtySegment,
    RefSegment,
    StcSegment,
    StSegment,
    SvcSegment,
    TrnSegment,
)


class HeaderStSegment(StSegment):
    """
    Transaction set header for the 277CA.
    """

    transaction_set_identifier_code: Literal["277"]
    implementation_convention_reference: Literal["005010X214"]


class HeaderBhtSegment(BhtSegment):
    """
    Beginning of the 277CA: an information source, receiver, provider and patient hierarchy (0085), a status
    purpose (08) and a receipt acknowledgment transaction type (TH).
    """

    hierarchical_structure_code: Literal["0085"]
    transaction_set_purpose_code: Literal["08"]
    transaction_type_code: Literal["TH"]


class AcknowledgmentStcSegment(StcSegment):
    """
    Status of a unit of work, a provider's claims or one claim.

    STC03 says whether the item was accepted (WQ) or rejected (U). STC04 carries the charges the status covers.
    STC02 is used at every level but the provider level, so it is optional here.
    """

    class ActionCode(str, Enum):
        """
        Code values for STC03
        """

        ACCEPTED = "WQ"
        REJECTED = "U"

    status_effective_date: Optional[Union[str, datetime.datetime, datetime.date]] = None
    action_code: ActionCode
    total_claim_charge_amount: Decimal


class Loop2220DStcSegment(AcknowledgmentStcSegment):
    """
    Status of one service line. The line carries no charge amount in STC04 (its charge is in SVC02).
    """

    total_claim_charge_amount: Optional[Decimal] = None


class Loop2000AHlSegment(HlSegment):
    """
    Information source level.
    """

    hierarchical_parent_id_number: Optional[str] = None
    hierarchical_level_code: Literal["20"]
    hierarchical_child_code: Literal["1"]


class Loop2100ANm1Segment(Nm1Segment):
    """
    Information source name: the payer or clearinghouse that received the claims.
    """

    class EntityIdentifierCode(str, Enum):
        """
        Code values for NM101
        """

        PAYER = "PR"
        CLEARINGHOUSE = "AY"

    class IdentificationCodeQualifier(str, Enum):
        """
        Code values for NM108
        """

        ELECTRONIC_TRANSMITTER_IDENTIFICATION_NUMBER = "46"
        FEDERAL_TAXPAYER_IDENTIFICATION_NUMBER = "FI"
        PAYER_IDENTIFICATION = "PI"
        CMS_PLAN_ID = "XV"

    entity_identifier_code: EntityIdentifierCode
    entity_type_qualifier: Literal["2"]
    identification_code_qualifier: IdentificationCodeQualifier
    identification_code: str = Field(min_length=2, max_length=80)


class Loop2200ATrnSegment(TrnSegment):
    """
    Information source trace: the source's own identifier for this acknowledgment.
    """

    trace_type_code: Literal["1"]
    originating_company_identifier: Optional[str] = None


class Loop2200ADtpSegment(DtpSegment):
    """
    The date the claims were received (050) or processed (009).
    """

    class DateTimeQualifier(str, Enum):
        """
        Code values for DTP01
        """

        RECEIVED = "050"
        PROCESS = "009"

    date_time_qualifier: DateTimeQualifier
    date_time_period_format_qualifier: Literal["D8"]


class Loop2000BHlSegment(HlSegment):
    """
    Information receiver level. HL04 is 1 when provider levels follow and 0 when the unit of work was rejected.
    """

    hierarchical_level_code: Literal["21"]


class Loop2100BNm1Segment(Nm1Segment):
    """
    Information receiver name: the submitter of the claims.
    """

    entity_identifier_code: Literal["41"]
    identification_code_qualifier: Literal["46"]
    identification_code: str = Field(min_length=2, max_length=80)


class Loop2200BTrnSegment(TrnSegment):
    """
    Information receiver trace: the submitter's batch identifier (BHT03 of the claim transaction).
    """

    trace_type_code: Literal["2"]
    originating_company_identifier: Optional[str] = None


class Loop2200BQtySegment(QtySegment):
    """
    Number of claims accepted (90) or rejected (AA) in the unit of work.
    """

    class QuantityQualifier(str, Enum):
        """
        Code values for QTY01
        """

        ACCEPTED = "90"
        REJECTED = "AA"

    quantity_qualifier: QuantityQualifier


class AcknowledgmentAmtSegment(AmtSegment):
    """
    Total charges accepted (YU) or rejected (YY), at the receiver and provider levels.
    """

    class AmountQualifierCode(str, Enum):
        """
        Code values for AMT01
        """

        ACCEPTED = "YU"
        REJECTED = "YY"

    amount_qualifier_code: AmountQualifierCode


class Loop2000CHlSegment(HlSegment):
    """
    Billing provider level.
    """

    hierarchical_level_code: Literal["19"]


class Loop2100CNm1Segment(Nm1Segment):
    """
    Billing provider name.
    """

    class IdentificationCodeQualifier(str, Enum):
        """
        Code values for NM108
        """

        FEDERAL_TAXPAYER_IDENTIFICATION_NUMBER = "FI"
        NATIONAL_PROVIDER_IDENTIFIER = "XX"

    entity_identifier_code: Literal["85"]
    name_last_or_organization_name: Optional[str] = Field(
        None, min_length=1, max_length=60
    )
    identification_code_qualifier: IdentificationCodeQualifier
    identification_code: str = Field(min_length=2, max_length=80)


class Loop2200CTrnSegment(TrnSegment):
    """
    Billing provider trace. TRN02 may be 0 when the sender has no value to give.
    """

    trace_type_code: Literal["1"]
    originating_company_identifier: Optional[str] = None


class Loop2200CRefSegment(RefSegment):
    """
    Billing provider secondary identifier.
    """

    class ReferenceIdentificationQualifier(str, Enum):
        """
        Code values for REF01
        """

        STATE_LICENSE_NUMBER = "0B"
        PROVIDER_UPIN_NUMBER = "1G"
        PAYER_PROVIDER_NUMBER = "G2"
        LOCATION_NUMBER = "LU"
        SOCIAL_SECURITY_NUMBER = "SY"
        TAX_IDENTIFICATION_NUMBER = "TJ"

    reference_identification_qualifier: ReferenceIdentificationQualifier


class Loop2200CQtySegment(QtySegment):
    """
    Number of the provider's claims accepted (QA) or rejected (QC).
    """

    class QuantityQualifier(str, Enum):
        """
        Code values for QTY01
        """

        ACCEPTED = "QA"
        REJECTED = "QC"

    quantity_qualifier: QuantityQualifier


class Loop2000DHlSegment(HlSegment):
    """
    Patient level. HL04 is not used at this level.
    """

    hierarchical_level_code: Literal["PT"]
    hierarchical_child_code: Optional[str] = Field(
        None, min_length=1, max_length=1, pattern="^[01]$"
    )


class Loop2100DNm1Segment(Nm1Segment):
    """
    Patient name.
    """

    class IdentificationCodeQualifier(str, Enum):
        """
        Code values for NM108
        """

        STANDARD_UNIQUE_HEALTH_IDENTIFIER = "II"
        MEMBER_IDENTIFICATION_NUMBER = "MI"

    entity_identifier_code: Literal["QC"]
    entity_type_qualifier: Literal["1"]
    identification_code_qualifier: IdentificationCodeQualifier
    identification_code: str = Field(min_length=2, max_length=80)


class Loop2200DTrnSegment(TrnSegment):
    """
    Claim trace: the patient control number (CLM01) of the claim, as it was sent.
    """

    trace_type_code: Literal["2"]
    originating_company_identifier: Optional[str] = None


class Loop2200DRefSegment(RefSegment):
    """
    Claim references.
    """

    class ReferenceIdentificationQualifier(str, Enum):
        """
        Code values for REF01
        """

        PAYER_CLAIM_CONTROL_NUMBER = "1K"
        CLEARINGHOUSE_CLAIM_NUMBER = "D9"
        INSTITUTIONAL_BILL_TYPE = "BLT"

    reference_identification_qualifier: ReferenceIdentificationQualifier


class ServiceDateDtpSegment(DtpSegment):
    """
    Service date or date range of a claim or a service line.
    """

    date_time_qualifier: Literal["472"]


class Loop2220DSvcSegment(SvcSegment):
    """
    Service line as it was billed: procedure or revenue code, charge, and units.
    """

    line_item_provider_payment_amount: Optional[Decimal] = None


class Loop2220DRefSegment(RefSegment):
    """
    Service line references: the line item control number (FJ) or a prescription number (XZ).
    """

    class ReferenceIdentificationQualifier(str, Enum):
        """
        Code values for REF01
        """

        LINE_ITEM_CONTROL_NUMBER = "FJ"
        PRESCRIPTION_NUMBER = "XZ"

    reference_identification_qualifier: ReferenceIdentificationQualifier
