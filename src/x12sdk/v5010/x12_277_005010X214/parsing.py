"""
parsing.py

Parses X12 277 005010X214 segments (the 277CA) into a transactional domain model.

Loop parsing functions are implemented as set_[description]_loop(context: X12ParserContext, segment_data: Dict).

Each hierarchical level is added to the most recent level above it. The HL parent numbers are checked against that
nesting when the model is loaded, so an HL naming any other parent is reported there.
"""

from enum import Enum
from typing import Dict

from x12sdk.parsing import X12ParserContext, match


class TransactionLoops(str, Enum):
    """
    The loops used to support the 277 005010X214 format.
    """

    HEADER = "header"
    INFORMATION_SOURCE_LEVEL = "loop_2000a"
    INFORMATION_SOURCE_NAME = "loop_2100a"
    INFORMATION_SOURCE_TRACE = "loop_2200a"
    INFORMATION_RECEIVER_LEVEL = "loop_2000b"
    INFORMATION_RECEIVER_NAME = "loop_2100b"
    INFORMATION_RECEIVER_TRACE = "loop_2200b"
    BILLING_PROVIDER_LEVEL = "loop_2000c"
    BILLING_PROVIDER_NAME = "loop_2100c"
    BILLING_PROVIDER_TRACE = "loop_2200c"
    PATIENT_LEVEL = "loop_2000d"
    PATIENT_NAME = "loop_2100d"
    CLAIM_STATUS_TRACKING = "loop_2200d"
    SERVICE_LINE = "loop_2220d"
    FOOTER = "footer"


def _information_source(context: X12ParserContext) -> Dict:
    """Returns the current information source record."""
    return context.transaction_data[TransactionLoops.INFORMATION_SOURCE_LEVEL][-1]


def _information_receiver(context: X12ParserContext) -> Dict:
    """Returns the current information receiver record."""
    return _information_source(context)[TransactionLoops.INFORMATION_RECEIVER_LEVEL][-1]


def _billing_provider(context: X12ParserContext) -> Dict:
    """Returns the current billing provider record."""
    return _information_receiver(context)[TransactionLoops.BILLING_PROVIDER_LEVEL][-1]


def _add_level(
    parent: Dict, loop_name: TransactionLoops, context, seed: Dict = None
) -> Dict:
    """Appends a new loop to its parent and makes it the current loop."""
    parent.setdefault(loop_name, []).append(dict(seed or {}))
    record = parent[loop_name][-1]
    context.set_loop_context(loop_name, record)
    return record


def _set_child(
    parent: Dict, loop_name: TransactionLoops, context, seed: Dict = None
) -> None:
    """Sets a single (non-repeating) child loop and makes it the current loop."""
    parent[loop_name] = dict(seed or {})
    context.set_loop_context(loop_name, parent[loop_name])


@match("ST")
def set_header_loop(context: X12ParserContext, segment_data: Dict) -> None:
    """
    Sets the transaction set header loop for the 277CA.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    context.set_loop_context(
        TransactionLoops.HEADER, context.transaction_data[TransactionLoops.HEADER]
    )


@match("HL", {"hierarchical_level_code": "20"})
def set_information_source_loop(context: X12ParserContext, segment_data: Dict):
    """
    Sets the information source level.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    _add_level(
        context.transaction_data, TransactionLoops.INFORMATION_SOURCE_LEVEL, context
    )


@match("NM1", {"entity_identifier_code": ["PR", "AY"]})
def set_information_source_name_loop(
    context: X12ParserContext, segment_data: Dict
) -> None:
    """
    Sets the information source name loop.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    if context.loop_name == TransactionLoops.INFORMATION_SOURCE_LEVEL:
        _set_child(
            _information_source(context),
            TransactionLoops.INFORMATION_SOURCE_NAME,
            context,
        )


@match("HL", {"hierarchical_level_code": "21"})
def set_information_receiver_loop(
    context: X12ParserContext, segment_data: Dict
) -> None:
    """
    Sets the information receiver level.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    _add_level(
        _information_source(context),
        TransactionLoops.INFORMATION_RECEIVER_LEVEL,
        context,
    )


@match("NM1", {"entity_identifier_code": "41"})
def set_information_receiver_name_loop(
    context: X12ParserContext, segment_data: Dict
) -> None:
    """
    Sets the information receiver name loop.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    if context.loop_name == TransactionLoops.INFORMATION_RECEIVER_LEVEL:
        _set_child(
            _information_receiver(context),
            TransactionLoops.INFORMATION_RECEIVER_NAME,
            context,
        )


@match("HL", {"hierarchical_level_code": "19"})
def set_billing_provider_loop(context: X12ParserContext, segment_data: Dict) -> None:
    """
    Sets the billing provider level.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    _add_level(
        _information_receiver(context), TransactionLoops.BILLING_PROVIDER_LEVEL, context
    )


@match("NM1", {"entity_identifier_code": "85"})
def set_billing_provider_name_loop(
    context: X12ParserContext, segment_data: Dict
) -> None:
    """
    Sets the billing provider name loop.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    if context.loop_name == TransactionLoops.BILLING_PROVIDER_LEVEL:
        _set_child(
            _billing_provider(context), TransactionLoops.BILLING_PROVIDER_NAME, context
        )


@match("HL", {"hierarchical_level_code": "PT"})
def set_patient_loop(context: X12ParserContext, segment_data: Dict) -> None:
    """
    Sets the patient level.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    context.patient_record = _add_level(
        _billing_provider(context), TransactionLoops.PATIENT_LEVEL, context
    )


@match("NM1", {"entity_identifier_code": "QC"})
def set_patient_name_loop(context: X12ParserContext, segment_data: Dict) -> None:
    """
    Sets the patient name loop.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    if context.loop_name == TransactionLoops.PATIENT_LEVEL:
        _set_child(context.patient_record, TransactionLoops.PATIENT_NAME, context)


@match("TRN")
def set_trace_loop(context: X12ParserContext, segment_data: Dict) -> None:
    """
    Opens the trace loop that follows a name loop: 2200A, 2200B or 2200C after its name, or a new 2200D claim loop
    after the patient name or the previous claim.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    loop_name = context.loop_name
    if loop_name == TransactionLoops.INFORMATION_SOURCE_NAME:
        _set_child(
            _information_source(context),
            TransactionLoops.INFORMATION_SOURCE_TRACE,
            context,
            {"dtp_segment": []},
        )
    elif loop_name == TransactionLoops.INFORMATION_RECEIVER_NAME:
        _set_child(
            _information_receiver(context),
            TransactionLoops.INFORMATION_RECEIVER_TRACE,
            context,
            {"stc_segment": [], "qty_segment": [], "amt_segment": []},
        )
    elif loop_name == TransactionLoops.BILLING_PROVIDER_NAME:
        _set_child(
            _billing_provider(context),
            TransactionLoops.BILLING_PROVIDER_TRACE,
            context,
            {
                "stc_segment": [],
                "ref_segment": [],
                "qty_segment": [],
                "amt_segment": [],
            },
        )
    elif loop_name in (
        TransactionLoops.PATIENT_NAME,
        TransactionLoops.CLAIM_STATUS_TRACKING,
        TransactionLoops.SERVICE_LINE,
    ):
        _add_level(
            context.patient_record,
            TransactionLoops.CLAIM_STATUS_TRACKING,
            context,
            {"stc_segment": [], "ref_segment": []},
        )


@match("SVC")
def set_service_line_loop(context: X12ParserContext, segment_data: Dict) -> None:
    """
    Sets a service line loop under the current claim.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    if context.loop_name in (
        TransactionLoops.CLAIM_STATUS_TRACKING,
        TransactionLoops.SERVICE_LINE,
    ):
        claim = context.patient_record[TransactionLoops.CLAIM_STATUS_TRACKING][-1]
        _add_level(
            claim,
            TransactionLoops.SERVICE_LINE,
            context,
            {"stc_segment": [], "ref_segment": []},
        )


@match("SE")
def set_footer_loop(context: X12ParserContext, segment_data: Dict) -> None:
    """
    Sets the transaction set footer loop.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """
    context.set_loop_context(
        TransactionLoops.FOOTER, context.transaction_data[TransactionLoops.FOOTER]
    )
