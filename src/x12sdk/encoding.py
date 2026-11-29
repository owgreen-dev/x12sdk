"""
encoding.py

Custom JSON Encoder used to support data types not included in the JSON Specification.
"""

import base64
import datetime
import decimal
import uuid
from json import JSONEncoder
from typing import Any


class X12JsonEncoder(JSONEncoder):
    """
    Provides additional encoding support for the following types:
    - UUID fields
    - date, datetime, and time fields
    - byte fields
    - Decimal fields
    """

    def default(self, o: Any) -> Any:
        """
        Overridden to customize the encoding process.
        :param o: The current object to encode
        """
        if isinstance(o, (datetime.date, datetime.datetime, datetime.time)):
            return o.isoformat()
        elif isinstance(o, uuid.UUID):
            return str(o)
        elif isinstance(o, bytes):
            return base64.b64encode(o).decode()
        elif isinstance(o, decimal.Decimal):
            # A JSON number when a double holds the value exactly (the usual
            # case, so existing consumers see no change); otherwise a string,
            # since a double would silently round it.
            as_float = float(o)
            return as_float if decimal.Decimal(repr(as_float)) == o else str(o)
        else:
            return super().default(o)
