"""
models.py

Base models for X12 parsing and validation.
"""

import abc
import datetime
import functools
import re
from decimal import Decimal
from enum import Enum
from typing import Any, ClassVar, FrozenSet, List, Optional, Tuple, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, model_validator

# An X12 decimal ("R") element: optional minus, digits, optional decimal point.
# No exponent, plus sign, digit separator, NaN or infinity, and at most 18
# digits. ASCII digits only: \d would also match Arabic-Indic, full-width and
# other digits, which Decimal accepts.
_X12_DECIMAL = re.compile(r"-?([0-9]+(\.[0-9]*)?|\.[0-9]+)")
_X12_DECIMAL_MAX_DIGITS = 18


def _mentions_decimal(annotation: Any) -> bool:
    if annotation is Decimal:
        return True
    return any(_mentions_decimal(arg) for arg in get_args(annotation))


@functools.lru_cache(maxsize=None)
def _decimal_fields(model: type) -> FrozenSet[str]:
    """The names of a segment model's fields that hold a Decimal."""
    return frozenset(
        name
        for name, field in model.model_fields.items()
        if _mentions_decimal(field.annotation)
    )


def _check_x12_decimal(name: str, value: Any) -> None:
    """
    Refuses a decimal that X12 does not allow.

    Python's Decimal also accepts forms such as ``1E+999999999``, ``1_000``,
    ``+5`` and non-ASCII digits, which X12 does not: some make sums overflow
    or writing allocate a string of a billion digits, and all would be written
    back as different text. Surrounding whitespace is accepted. Raised
    messages name the field, never the value.
    """
    if isinstance(value, str):
        text = value.strip()
        if text:
            if not _X12_DECIMAL.fullmatch(text):
                raise ValueError(f"{name} must be a plain decimal number")
            # Once matched, text holds only '-', '.' and ASCII digits with at
            # most one leading '-' and one '.', so digit count is arithmetic.
            digits = len(text) - (text[0] == "-") - ("." in text)
            if digits > _X12_DECIMAL_MAX_DIGITS:
                raise ValueError(
                    f"{name} has more than {_X12_DECIMAL_MAX_DIGITS} digits"
                )
    elif isinstance(value, Decimal) and value.is_finite() and value:
        if value.adjusted() >= _X12_DECIMAL_MAX_DIGITS or (
            value.as_tuple().exponent < -_X12_DECIMAL_MAX_DIGITS
        ):
            raise ValueError(f"{name} has more than {_X12_DECIMAL_MAX_DIGITS} digits")


def _field_type(annotation: Any) -> Any:
    """
    Returns the model/scalar type an annotation ultimately refers to.

    ``Optional[List[Loop2300]]`` -> ``Loop2300``, ``str`` -> ``str``. Used in
    place of Pydantic v1's ``ModelField.type_``.
    """
    while True:
        args = [a for a in get_args(annotation) if a is not type(None)]
        if not args:
            return annotation
        annotation = args[0]


def _is_list_field(annotation: Any) -> bool:
    """
    True when an annotation declares a list, including ``Optional[List[T]]``.

    Replaces Pydantic v1's ``ModelField.shape == SHAPE_LIST``.
    """
    if get_origin(annotation) is list:
        return True
    return any(
        get_origin(arg) is list for arg in get_args(annotation) if arg is not type(None)
    )


@functools.lru_cache(maxsize=512)
def _list_field_names(model: type) -> Tuple[str, ...]:
    """The names of a group model's fields that declare a list."""
    return tuple(
        name
        for name, field in model.model_fields.items()
        if _is_list_field(field.annotation)
    )


class X12Delimiters(BaseModel):
    """
    X12Delimiters models the message delimiters used within a X12 transaction.
    """

    element_separator: str = Field("*", min_length=1, max_length=1)
    repetition_separator: str = Field("^", min_length=1, max_length=1)
    segment_terminator: str = Field("~", min_length=1, max_length=1)
    component_separator: str = Field(":", min_length=1, max_length=1)
    # the model is immutable and hashable
    model_config = ConfigDict(frozen=True)

    @model_validator(mode="after")
    def _distinct_and_not_data(self) -> "X12Delimiters":
        """
        The four delimiters must differ, and the element separator, component
        separator and segment terminator must not be letters, digits or
        spaces, which appear in data. (The repetition separator position holds
        the letter ``U`` in 4010 interchanges, so it is only required to differ.)
        """
        values = (
            self.element_separator,
            self.repetition_separator,
            self.segment_terminator,
            self.component_separator,
        )
        if len(set(values)) != len(values):
            raise ValueError("the four X12 delimiters must all be different")
        for name in ("element_separator", "segment_terminator", "component_separator"):
            character = getattr(self, name)
            if character.isalnum() or character == " ":
                raise ValueError(f"the {name} must not be a letter, digit or space")
        # Delimiters must be ASCII and not NUL or whitespace: such characters
        # are invisible or ambiguous in data (TAB, U+3000, NUL). The ASCII
        # separator controls 0x1C to 0x1F stay allowed; some senders use them.
        for name in (
            "element_separator",
            "repetition_separator",
            "segment_terminator",
            "component_separator",
        ):
            character = getattr(self, name)
            if character in ("\r", "\n") and name == "segment_terminator":
                continue
            if (
                not character.isascii()
                or character == "\x00"
                # Python counts 0x1C to 0x1F as whitespace; they are allowed
                or (
                    character.isspace()
                    and character not in ("\r", "\n")
                    and not "\x1c" <= character <= "\x1f"
                )
                or character == "\x7f"
            ):
                raise ValueError(
                    f"the {name} must be a visible ASCII character or an ASCII "
                    "separator control (0x1C to 0x1F)"
                )
        # Line breaks between segments are layout, which the reader removes,
        # so only the segment terminator may be one.
        for name in (
            "element_separator",
            "component_separator",
            "repetition_separator",
        ):
            if getattr(self, name) in ("\r", "\n"):
                raise ValueError(f"the {name} must not be a line break")
        return self


class X12SegmentName(str, Enum):
    """
    Supported X12 Segment Names
    """

    AAA = "AAA"
    ACT = "ACT"
    AK1 = "AK1"
    AK2 = "AK2"
    AK9 = "AK9"
    AMT = "AMT"
    BGN = "BGN"
    BHT = "BHT"
    BPR = "BPR"
    CAS = "CAS"
    CLM = "CLM"
    CLP = "CLP"
    CL1 = "CL1"
    CN1 = "CN1"
    COB = "COB"
    CR1 = "CR1"
    CR2 = "CR2"
    CR3 = "CR3"
    CR5 = "CR5"
    CR6 = "CR6"
    CR7 = "CR7"
    CRC = "CRC"
    CTP = "CTP"
    CTX = "CTX"
    CUR = "CUR"
    DMG = "DMG"
    DN1 = "DN1"
    DN2 = "DN2"
    DSB = "DSB"
    DTM = "DTM"
    DTP = "DTP"
    EB = "EB"
    EC = "EC"
    EQ = "EQ"
    FRM = "FRM"
    GE = "GE"
    GS = "GS"
    HCP = "HCP"
    HD = "HD"
    HI = "HI"
    HL = "HL"
    HLH = "HLH"
    HSD = "HSD"
    ICM = "ICM"
    IDC = "IDC"
    IEA = "IEA"
    III = "III"
    IK3 = "IK3"
    IK4 = "IK4"
    IK5 = "IK5"
    INS = "INS"
    ISA = "ISA"
    K3 = "K3"
    LE = "LE"
    LIN = "LIN"
    LUI = "LUI"
    LQ = "LQ"
    LS = "LS"
    LX = "LX"
    MEA = "MEA"
    MIA = "MIA"
    MOA = "MOA"
    MPI = "MPI"
    MSG = "MSG"
    N1 = "N1"
    N3 = "N3"
    N4 = "N4"
    NM1 = "NM1"
    NTE = "NTE"
    OI = "OI"
    PAT = "PAT"
    PER = "PER"
    PLA = "PLA"
    PLB = "PLB"
    PRV = "PRV"
    PS1 = "PS1"
    PWK = "PWK"
    QTY = "QTY"
    RDM = "RDM"
    REF = "REF"
    SBR = "SBR"
    SE = "SE"
    ST = "ST"
    STC = "STC"
    SVC = "SVC"
    SV1 = "SV1"
    SV2 = "SV2"
    SV3 = "SV3"
    SV5 = "SV5"
    SVD = "SVD"
    TA1 = "TA1"
    TOO = "TOO"
    TRN = "TRN"
    TS2 = "TS2"
    TS3 = "TS3"


class X12Segment(abc.ABC, BaseModel):
    """
    X12BaseSegment serves as the abstract base class for all X12 segment models.
    """

    delimiters: Optional[X12Delimiters] = None
    segment_name: X12SegmentName
    # hide_input_in_errors: a ValidationError's text would otherwise quote the
    # rejected value, and X12 values are often PHI that ends up in logs.
    model_config = ConfigDict(
        use_enum_values=True, extra="forbid", hide_input_in_errors=True
    )

    #: Fields whose value is itself a delimiter character (ISA11, ISA16), and
    #: so are exempt from the delimiter check in :meth:`x12`.
    x12_delimiter_fields: ClassVar[FrozenSet[str]] = frozenset()

    @model_validator(mode="before")
    @classmethod
    def _refuse_a_repeated_segment(cls, values):
        """
        Names a segment that may appear only once in its loop and is repeated:
        the parser hands it over as a list. Anything else is left to pydantic.
        """
        if isinstance(values, list) and len(values) > 1:
            default = cls.model_fields["segment_name"].default
            name = getattr(default, "value", cls.__name__)
            raise ValueError(f"{name} segment is repeated; it may appear only once")
        return values

    @model_validator(mode="before")
    @classmethod
    def _plain_x12_decimals(cls, values: Any) -> Any:
        if isinstance(values, dict):
            check = _check_x12_decimal
            for name in _decimal_fields(cls):
                value = values.get(name)
                if value is None:
                    continue
                if isinstance(value, list):
                    for item in value:
                        check(name, item)
                else:
                    check(name, value)
        return values

    def _process_multivalue_field(
        self,
        field_name: str,
        field_value: List,
        custom_delimiters: X12Delimiters = None,
    ) -> str:
        """
        Converts a X12 multi-value (list) field into a a single delimited string.

        A "multi-value" field is a field which contains sub-fields, or components, or allows repeats.
        The X12 specification uses separate delimiters for component and repeating fields.

        By default the method will use default X12 delimiters. Custom delimiters may be specified if desired using
        the `custom_delimiters` parameter.

        :param field_name: The field name used to lookup field metadata.
        :param field_value: The field's list values
        :param custom_delimiters: Used when custom delimiters are required. Defaults to None.
        """

        delimiters = custom_delimiters or X12Delimiters()
        extra = type(self).model_fields[field_name].json_schema_extra or {}
        is_component_field: bool = extra.get("is_component", False)
        if is_component_field:
            join_character = delimiters.component_separator
        else:
            join_character = delimiters.repetition_separator
        # Items of a composite or repeating element must not contain any
        # delimiter, or they would shift the components or repetitions after them.
        for item in field_value:
            self._refuse_delimiters(field_name, item, delimiters, every=True)
        return join_character.join(field_value)

    def _refuse_delimiters(
        self, field_name: str, value: Any, delimiters: X12Delimiters, every: bool
    ) -> None:
        """
        Refuses a value that would change the structure of the written X12.

        A segment terminator or element separator inside a value would end
        the element or segment early and let the rest of the value be read as
        new elements or segments (X12 injection). ``every`` also checks the
        component and repetition separators, for items of composite and
        repeating elements. The error names the field, never the value.
        """
        if not isinstance(value, str) or field_name in self.x12_delimiter_fields:
            return
        # A line break is never data: the reader removes it between segments
        # and refuses it inside one, so a value holding one can't be read back.
        if (
            delimiters.segment_terminator in value
            or delimiters.element_separator in value
            or "\r" in value
            or "\n" in value
            or (
                every
                and (
                    delimiters.component_separator in value
                    or delimiters.repetition_separator in value
                )
            )
        ):
            raise ValueError(
                f"{type(self).__name__}.{field_name} contains an X12 delimiter "
                "character or a line break; values must not contain the segment "
                "terminator, the element separator or a line break (nor, in "
                "composite or repeating elements, the component or repetition "
                "separator)"
            )

    def x12(self, custom_delimiters: X12Delimiters = None) -> str:
        """
        Generates a X12 formatted string for the segment.
        By default, the method will use default X12 delimiters. Custom delimiters may be specified if desired using
        the `custom_delimiters` parameter.

        :param custom_delimiters: Used when custom delimiters are required. Defaults to None.
        :return: the X12 representation of the model instance
        """

        delimiters = custom_delimiters or X12Delimiters()
        x12_values = []
        for k, v in self.model_dump(exclude={"delimiters"}).items():
            if isinstance(v, str):
                self._refuse_delimiters(k, v, delimiters, every=False)
                x12_values.append(v)
            elif isinstance(v, list):
                x12_values.append(
                    self._process_multivalue_field(k, v, custom_delimiters=delimiters)
                )
            elif isinstance(v, datetime.datetime):
                x12_values.append(v.strftime("%Y%m%d%H%M"))
            elif isinstance(v, datetime.date):
                x12_values.append(v.strftime("%Y%m%d"))
            elif isinstance(v, datetime.time):
                x12_values.append(v.strftime("%H%M"))
            elif isinstance(v, Decimal):
                # Decimal keeps the scale it was parsed with, so "2" stays "2"
                # and "545.00" stays "545.00". "f" avoids scientific notation.
                x12_values.append(format(v, "f"))
            elif v is None:
                x12_values.append("")
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
                x12_values.append(str(v))
            else:
                # bytes, tuples, sets and other objects assigned after
                # validation would be written as their repr, unchecked
                raise ValueError(
                    f"{type(self).__name__}.{k} holds a {type(v).__name__}, "
                    "which can't be written as an X12 element"
                )

        x12_str = delimiters.element_separator.join(x12_values).rstrip(
            delimiters.element_separator
        )
        return x12_str + delimiters.segment_terminator


class X12SegmentGroup(abc.ABC, BaseModel):
    """
    Abstract base class for a container, typically a loop or transaction, which groups x12 segments.
    """

    # Pydantic applies hide_input_in_errors from the model being validated,
    # which for a parsed file is the transaction (a group), not the segment.
    model_config = ConfigDict(hide_input_in_errors=True)

    #: Set on a transaction whose parser names each segment that is in a loop
    #: with no field for it, instead of reporting only the segment count.
    _names_stray_segments: ClassVar[bool] = False

    @model_validator(mode="before")
    @classmethod
    def _wrap_single_repeatable_segments(cls, values):
        """
        Accepts a single segment record where the model declares a list.

        The parser stores the first occurrence of a segment as a dict and only
        appends when the loop initializer pre-seeded a list. If an initializer
        misses a repeatable segment, the model would otherwise reject a bare
        dict for a ``List[...]`` field. Wrapping it here keeps a missed
        pre-seed from being a validation failure.
        """
        if not isinstance(values, dict):
            return values
        for name in _list_field_names(cls):
            value = values.get(name)
            if isinstance(value, dict):
                values[name] = [value]
        return values

    def x12(
        self, use_new_lines: bool = True, custom_delimiters: X12Delimiters = None
    ) -> str:
        """
        Generates a X12 formatted string for the segment.

        By default the method will use default X12 delimiters. Custom delimiters may be specified if desired using
        the `custom_delimiters` parameter.

        :param use_new_lines: Indicates if the X12 output includes newline characters. Defaults to True.
        :param custom_delimiters: Used when custom delimiters are required. Defaults to None.
        :return: Generates a X12 representation of the loop using its segments.
        """
        delimiters = custom_delimiters or X12Delimiters()
        x12_segments: List[str] = []
        fields = [
            name
            for name, field in type(self).model_fields.items()
            if hasattr(_field_type(field.annotation), "x12")
        ]

        for field_name in fields:
            field_instance = getattr(self, field_name)

            if field_instance is None:
                continue
            elif isinstance(field_instance, list):
                for item in field_instance:
                    if isinstance(item, X12Segment):
                        x12_segments.append(item.x12(custom_delimiters=delimiters))
                    else:
                        x12_segments.append(
                            item.x12(
                                use_new_lines=use_new_lines,
                                custom_delimiters=delimiters,
                            )
                        )
            else:
                if isinstance(field_instance, X12Segment):
                    x12_segments.append(
                        field_instance.x12(custom_delimiters=delimiters)
                    )
                else:
                    x12_segments.append(
                        field_instance.x12(
                            use_new_lines=use_new_lines, custom_delimiters=delimiters
                        )
                    )

        join_char: str = "\n" if use_new_lines else ""
        return join_char.join(x12_segments)
