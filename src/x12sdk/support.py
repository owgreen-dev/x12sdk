"""
support.py

Convenience functions for X12 Processing.
"""

import datetime
import os
import re
from typing import Dict, Union

from pydantic import BaseModel

from .config import IsaDelimiters

# maps a X12 transaction implementation version to the latest version in the "major" version
X12_IMPLEMENTATION_VERSIONS = {
    # benefit enrollment and maintenance
    "005010X220": "005010X220A1",
    "005010X220A1": "005010X220A1",
    # claims status
    "005010X212": "005010X212",
    # claim acknowledgment (277CA)
    "005010X214": "005010X214",
    # implementation acknowledgment
    "005010X231": "005010X231A1",
    "005010X231A1": "005010X231A1",
    # claim payment
    "005010X221": "005010X221A1",
    "005010X221A1": "005010X221A1",
    # eligibility inquiry
    "005010X279": "005010X279A1",
    "005010X279A1": "005010X279A1",
    # institutional claim
    "004010X096": "004010X096A1",
    "004010X096A1": "004010X096A1",
    "005010X223": "005010X223A3",
    "005010X223A1": "005010X223A3",
    "005010X223A2": "005010X223A3",
    "005010X223A3": "005010X223A3",
    # professional claim
    "004010X098": "004010X098A1",
    "004010X098A1": "004010X098A1",
    "005010X224": "005010X224A2",
    "005010X224A1": "005010X224A2",
    "005010X224A2": "005010X224A2",
    "005010X222": "005010X222A2",
    "005010X222A1": "005010X222A2",
    "005010X222A2": "005010X222A2",
}


def get_latest_implementation_version(requested_version: str) -> str:
    """
    Returns the latest implementation version for a requested version.
    For example, the claim payment specification includes the following versions: 005010X221 and 005010X221A1.

    get_latest_implementation_version("005010X221") returns "005010X221A1"
    get_latest_implementation_version("005010X221A1") returns "005010X221A1"

    :param requested_version: The requested version used for lookup.
    :returns: The latest implementation version
    :raises: KeyError if the requested version is not supported

    """
    if requested_version not in X12_IMPLEMENTATION_VERSIONS:
        # The version comes from the file; quote it only when it looks like one.
        shown = (
            requested_version
            if isinstance(requested_version, str)
            # the shape of a real version: 004010, 005010X221A1, ...
            and re.fullmatch(r"00[0-9]{3}0(X[0-9]{3}(A[0-9])?)?", requested_version)
            else "(not a version identifier)"
        )
        raise KeyError(
            f"Unable to match {shown} to a specification guide. {shown} is not supported"
        )
    return X12_IMPLEMENTATION_VERSIONS[requested_version]


def is_x12_data(input_data: str) -> bool:
    """
    Returns True if the input data appears to be a X12 message.

    :param input_data: Input data to evaluate
    :return: True if the input data is a x12 message, otherwise False
    """

    return isinstance(input_data, str) and input_data.startswith("ISA")


def is_x12_file(file_path: str) -> bool:
    """
    Returns true if the file path exists and is a x12 file.
    Environment and user variables are expanded within the file path.

    :param file_path: The file path to test.
    :return: True if the file path is a x12 file, otherwise false
    """

    if not file_path:
        return False

    if isinstance(file_path, os.PathLike):
        file_path = os.fspath(file_path)
    if not isinstance(file_path, str) or len(file_path) > 4096 or "\0" in file_path:
        return False

    expanded_path = os.path.expandvars(os.path.expanduser(file_path))
    # Only regular files: opening a FIFO, socket or device could block forever.
    if not os.path.isfile(expanded_path):
        return False

    try:
        with open(expanded_path, "r") as f:
            # ISA segment is first 106 characters
            isa_segment = f.read(IsaDelimiters.SEGMENT_LENGTH)
    except (OSError, UnicodeDecodeError):
        return False
    return is_x12_data(isa_segment)


def parse_interchange_date(date_string: str) -> datetime.date:
    """Parses a datetime.date from date fields in the ISA (interchange) segment"""

    return datetime.datetime.strptime(date_string, "%y%m%d").date()


def parse_x12_date(date_string: str) -> Union[datetime.date, datetime.datetime, None]:
    """
    Parses a datetime.date (CCYYMMDD) or datetime.datetime (CCYYMMDDHHMM) from
    a date field in an X12 transaction segment.

    An empty value is None, and a date or datetime is returned as it is. Any
    other value must be eight or twelve ASCII digits naming a real date.
    Otherwise a ValueError is raised, so a bad date is never read as empty.
    The message does not quote the value, which may be PHI (a birth date).
    """
    if date_string is None or date_string == "":
        return None
    if isinstance(date_string, datetime.date):
        return date_string
    if isinstance(date_string, str) and re.fullmatch(r"[0-9]{8}", date_string):
        fmt = "%Y%m%d"
    elif isinstance(date_string, str) and re.fullmatch(r"[0-9]{12}", date_string):
        fmt = "%Y%m%d%H%M"
    else:
        raise ValueError(
            "invalid date: expected CCYYMMDD or CCYYMMDDHHMM in ASCII digits"
        )
    try:
        parsed = datetime.datetime.strptime(date_string, fmt)
    except ValueError:
        # strptime's own message quotes the value
        raise ValueError("invalid date: not a calendar date or time") from None
    return parsed.date() if fmt == "%Y%m%d" else parsed


def count_segments(values: Dict) -> int:
    """
    Returns the number of segment records contained within a X12 data model.

    The X12 data model's top level structure includes the following keys:
    * header
    * <top level loop>:
    * footer
    The top level keys may contain additional nested structures which contain "segment" keys such as
    nm1_segment, st_segment, dtp_segment, se_segment, etc.

    :param values: The validated model values
    :returns: the total segment count
    """
    segment_count: int = 0

    for k, v in values.items():
        if k.endswith("_segment") and isinstance(v, dict):
            segment_count += 1
        elif k.endswith("_segment") and isinstance(v, list):
            segment_count += len(v)
        elif isinstance(v, BaseModel):
            segment_count += count_segments(v.model_dump())
        elif isinstance(v, list):
            for item in v:
                segment_count += (
                    count_segments(item.model_dump())
                    if hasattr(item, "model_dump")
                    else count_segments(item)
                )
        elif isinstance(v, dict):
            segment_count += count_segments(v)

    return segment_count


def parse_x12_major_version(x12_implementation_version) -> str:
    """
    Parses the x12 major version from an implementation version string.
    If the version is invalid, an empty string is returned.

    Example:
        x = parse_x12_major_version("005010X279A1")
        print(x)
        # prints 5010

        x = parse_x12_major_version("00501")
        print(x)
        # prints ""

    :param x12_implementation_version: The X12 implementation version typically conveyed in ST03
    :returns: The x12 major version or an empty string
    """
    if x12_implementation_version is None or len(x12_implementation_version) < 6:
        return ""

    return x12_implementation_version[2:6]


def shown_number(value) -> str:
    """
    A number from the file for an error message (an HL number, say): quoted
    only when it is a plain number of at most twelve digits, so a message
    never carries other file content, which may be PHI.
    """
    text = value if isinstance(value, str) else ""
    if re.fullmatch(r"[0-9]{1,12}", text):
        return repr(text)
    return "(not a plain number)" if value else "(empty)"


def shown_code(value) -> str:
    """
    A code from the file for an error message (a qualifier, an entity
    identifier): quoted only when it looks like an X12 code, one to three
    upper-case letters or digits. Anything else is not repeated.
    """
    text = value if isinstance(value, str) else getattr(value, "value", "")
    if isinstance(text, str) and re.fullmatch(r"[A-Z0-9]{1,3}", text):
        return repr(text)
    return "(not a code)" if value else "(empty)"
