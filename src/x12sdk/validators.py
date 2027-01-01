"""
validators.py

The validator functions in this module are reused across loops within a X12 transaction model.

Model validators have the signature (self) and are registered with
``model_validator(mode="after")``. They read field values through
``self.__dict__`` and return ``self``.

Field validators are registered with ``field_validator(<field name>)`` and take
either (cls, v) or (cls, v, info), where ``info.data`` holds the fields
validated before this one.
"""

import functools
from collections import defaultdict
from datetime import datetime
from typing import Dict, Tuple, Union

from pydantic import BaseModel, ValidationInfo, model_validator

from .support import count_segments, parse_x12_date, shown_number


@functools.lru_cache(maxsize=1)
def _date_period_qualifiers() -> Tuple[str, str]:
    """DTP format qualifiers imported lazily once (v5010.segments imports us)."""
    from x12sdk.v5010.segments import DtpSegment

    q = DtpSegment.DateTimePeriodFormatQualifier
    return (q.DATE_RANGE, q.SPECIFIC_DATE)


@functools.lru_cache(maxsize=512)
def _loop_field_names(model: type) -> Tuple[str, ...]:
    """Names of a group model's ``loop_*`` child fields."""
    return tuple(name for name in model.model_fields if name.startswith("loop_"))


def _validate_duplicate_codes(values: Dict, segment_name: str, code_field: str):
    """
    Validates duplicate code values for repeating segments.

    Example: Some transactional loops support multiple date, DTP, segments. For these cases this validation ensures
    that the date_time_qualifier is unique within the loop for the repeating segments.

    Given _validate_duplicate_codes(values, "amt_segment", "amount_qualifier_code"), the following segments are valid:
    AMT*D*411~
    AMT*A8*420~

    The following segments are invalid due to duplicate codes
    AMT*D*411~
    AMT*D*411~
    """
    # `or []` rather than a get() default: on a model built in Python the key
    # is always present and set to None. Only the parser pre-seeds a list, so
    # a get() default never fires and every constructed loop raised TypeError.
    segments = values.get(segment_name) or []
    # Fewer than two segments cannot hold duplicate codes; nothing to check.
    if len(segments) < 2:
        return values

    codes = defaultdict(int)
    for segment in segments:
        # account for differing internal representation: model vs dict,
        # without running model_dump() on every segment to read one field
        if isinstance(segment, dict):
            code = segment.get(code_field)
        elif isinstance(segment, BaseModel):
            code = segment.__dict__.get(code_field)
        else:
            code = segment.model_dump().get(code_field)
        codes[code] += 1

    duplicate_codes = {k for k, v in codes.items() if v > 1}
    if duplicate_codes:
        raise ValueError(
            f"Duplicate {segment_name}.{code_field} codes {duplicate_codes}"
        )
    return values


def validate_duplicate_ref_codes(self):
    """
    Validates that a loop does not contain duplicate REF codes.

    :param values: The validated transaction data.
    :raises: ValueError if duplicate REF codes are found.
    """
    values = self.__dict__
    _validate_duplicate_codes(
        values, "ref_segment", "reference_identification_qualifier"
    )
    return self


def validate_duplicate_amt_codes(self):
    """
    Validates that a loop does not contain duplicate REF codes.

    :param values: The validated transaction data.
    :raises: ValueError if duplicate REF codes are found.
    """
    values = self.__dict__
    _validate_duplicate_codes(values, "amt_segment", "amount_qualifier_code")
    return self


def validate_duplicate_date_qualifiers(self):
    """
    Validates that a loop does not contain duplicate DTP date qualifiers.

    :param values: The validated transaction data.
    :raises: ValueError if duplicate DTP date qualifiers are found.
    """
    values = self.__dict__
    _validate_duplicate_codes(values, "dtp_segment", "date_time_qualifier")
    return self


def validate_date_field(
    cls, v, info: ValidationInfo
) -> Union[datetime.date, str, None]:
    """
    Validates a date field using the segment's date_time_period_format_qualifier (D8 or RD8).
    The date_time_period_format_qualifier is used to indicate if a date field is a specific date or a date range.
    Specific dates are have a "D8" qualifier value, while date ranges are qualified using "RD8".

    :param v: The date field value
    :param info: Validation context; ``info.data`` holds the fields already validated.
    :return: The validated date field value
    :raises: ValueError if the date field value is an invalid format.
    """
    # A segment with no format qualifier (BPR16, PLB02, DTM02, PLA) holds a
    # plain date. Before 3.3.0 such a date was never checked at all.
    if "date_time_period_format_qualifier" not in cls.model_fields:
        return parse_x12_date(v)

    qualifier = info.data.get("date_time_period_format_qualifier")

    # the date field may be "optional" in which case the qualifier is not present
    # if the qualifier field is required, it will be validated at the field level
    if not qualifier:
        return v

    date_range_q, specific_date_q = _date_period_qualifiers()
    if qualifier == date_range_q:
        # Exactly two dates, the first on or before the second. The messages
        # never quote the value, which may be PHI.
        parts = v.split("-") if isinstance(v, str) else []
        if len(parts) != 2:
            raise ValueError("invalid date range: expected CCYYMMDD-CCYYMMDD")
        start, end = (parse_x12_date(part) for part in parts)
        if start is None or end is None or len(parts[0]) != 8 or len(parts[1]) != 8:
            raise ValueError("invalid date range: expected CCYYMMDD-CCYYMMDD")
        if start > end:
            raise ValueError("invalid date range: the start is after the end")
        return v
    if qualifier == specific_date_q:
        if isinstance(v, str) and len(v) != 8:
            raise ValueError("invalid date: expected CCYYMMDD")
        return parse_x12_date(v)
    # Another format (a year, a month, a time stamp): kept as written.
    return v


def validate_segment_count(self):
    """
    Validates the segment count conveyed in the transaction set footer, or SE segment.
    This function is only able to count "valid" segments since it is invoked as a "post" validator.

    :param values: The valid transaction set values.
    """
    values = self.__dict__
    expected_count: int = values["footer"].se_segment.transaction_segment_count

    if not expected_count:
        raise ValueError("Expected transaction count not found in SE segment")

    actual_count: int = count_segments(values)

    if expected_count != actual_count:
        raise ValueError(
            f"SE segment count {expected_count} != actual count {actual_count}"
        )

    return self


def validate_hl_linkage(self):
    """
    Validates that every HL segment's parent id names the HL it is nested
    under, and that no HL id repeats within the transaction.

    The check is structural rather than positional: it follows the model's
    own nesting (a patient loop sits inside its subscriber loop, a subscriber
    inside its billing provider) and requires each HL02 to equal the HL01 of
    the loop that contains it. A top-level HL must have no parent.

    Until 2.1.0 only the 270 and 271 enforced this; every 837 implementation
    and the 276/277 pair accepted a dangling parent id in silence. Found by
    the audit suite's mutation leg.
    """
    seen = set()

    def walk(group, enclosing_id):
        current = enclosing_id
        hl_segment = getattr(group, "hl_segment", None)
        if hl_segment is not None:
            hl_id = (hl_segment.hierarchical_id_number or "").strip()
            parent = (hl_segment.hierarchical_parent_id_number or "").strip()
            if hl_id in seen:
                raise ValueError(f"duplicate HL id {shown_number(hl_id)}")
            seen.add(hl_id)
            expected = (enclosing_id or "").strip()
            if parent != expected:
                where = (
                    f"nested under HL {shown_number(expected)}"
                    if expected
                    else "at the top level"
                )
                raise ValueError(
                    f"HL {shown_number(hl_id)} names parent {shown_number(parent)} "
                    f"but is {where}"
                )
            current = hl_id
        for name in _loop_field_names(type(group)):
            value = getattr(group, name, None)
            children = value if isinstance(value, list) else [value]
            for child in children:
                if child is not None and hasattr(type(child), "model_fields"):
                    walk(child, current)

    walk(self, None)
    return self


def reject_stray_loop_segments(loop_id: str):
    """
    Returns a validator for a loop model that names any segment the loop has
    no field for, instead of silently dropping it during model validation (the
    file would then fail only on its SE segment count).
    """

    def check(cls, data):
        if not isinstance(data, dict):
            return data
        for key in data:
            if (
                isinstance(key, str)
                and key.endswith("_segment")
                and key not in cls.model_fields
            ):
                name = key[: -len("_segment")].upper()
                raise ValueError(f"{name} inside loop {loop_id} is not allowed")
        return data

    return model_validator(mode="before")(classmethod(check))
