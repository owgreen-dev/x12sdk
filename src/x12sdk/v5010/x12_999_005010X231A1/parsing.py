"""
parsing.py

Parses X12 999 005010X231A1 segments into a transactional domain model.

Loop parsing functions are implemented as set_[description]_loop(context: X12ParserContext, segment_data: Dict).
CTX has no loop function: it belongs to whichever of the 2100 or 2110 loops
is open, so it is written to the current loop container.
"""

from enum import Enum
from typing import Dict

from x12sdk.parsing import X12ParserContext, match


class TransactionLoops(str, Enum):
    """
    The loops used to support the 999 005010X231A1 format.
    """

    HEADER = "header"
    TRANSACTION_SET_RESPONSE = "loop_2000"
    ERROR_IDENTIFICATION = "loop_2100"
    DATA_ELEMENT_NOTE = "loop_2110"
    FOOTER = "footer"


def _current_set_response(context: X12ParserContext) -> Dict:
    return context.transaction_data[TransactionLoops.TRANSACTION_SET_RESPONSE][-1]


@match("ST")
def set_header_loop(context: X12ParserContext, segment_data: Dict) -> None:
    """
    Sets the transaction set header loop for the 999 transaction set.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """

    context.set_loop_context(
        TransactionLoops.HEADER, context.transaction_data[TransactionLoops.HEADER]
    )


@match("AK2")
def set_transaction_set_response_loop(
    context: X12ParserContext, segment_data: Dict
) -> None:
    """
    Starts a 2000 loop: the answer for one transaction set.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """

    responses = context.transaction_data.setdefault(
        TransactionLoops.TRANSACTION_SET_RESPONSE, []
    )
    responses.append({"loop_2100": []})
    context.set_loop_context(TransactionLoops.TRANSACTION_SET_RESPONSE, responses[-1])


@match("IK3")
def set_error_identification_loop(
    context: X12ParserContext, segment_data: Dict
) -> None:
    """
    Starts a 2100 loop: one segment in error.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """

    set_response = _current_set_response(context)
    set_response[TransactionLoops.ERROR_IDENTIFICATION].append(
        {"ctx_segment": [], "loop_2110": []}
    )
    context.set_loop_context(
        TransactionLoops.ERROR_IDENTIFICATION,
        set_response[TransactionLoops.ERROR_IDENTIFICATION][-1],
    )


@match("IK4")
def set_data_element_note_loop(context: X12ParserContext, segment_data: Dict) -> None:
    """
    Starts a 2110 loop: one element in error, inside the current 2100 loop.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """

    error = _current_set_response(context)[TransactionLoops.ERROR_IDENTIFICATION][-1]
    error[TransactionLoops.DATA_ELEMENT_NOTE].append({"ctx_segment": []})
    context.set_loop_context(
        TransactionLoops.DATA_ELEMENT_NOTE,
        error[TransactionLoops.DATA_ELEMENT_NOTE][-1],
    )


@match("IK5")
def set_transaction_set_trailer_loop(
    context: X12ParserContext, segment_data: Dict
) -> None:
    """
    IK5 closes the 2000 loop, so it is written to that loop, not to an open
    2100 or 2110.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """

    set_response = _current_set_response(context)
    context.set_loop_context(TransactionLoops.TRANSACTION_SET_RESPONSE, set_response)


@match("AK9")
def set_footer_loop(context: X12ParserContext, segment_data: Dict) -> None:
    """
    Sets the transaction set footer loop, which AK9 opens.

    :param context: The X12Parsing context which contains the current loop and transaction record.
    :param segment_data: The current segment data
    """

    context.set_loop_context(
        TransactionLoops.FOOTER, context.transaction_data[TransactionLoops.FOOTER]
    )
