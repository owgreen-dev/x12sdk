"""
io.py

Reads X12 transaction sets into models, and writes models back out as a
complete X12 interchange.

The transaction models cover ST through SE. The interchange (ISA/IEA) and
functional group (GS/GE) envelopes are not modelled: the reader parses them
for delimiters and version and then discards them. :func:`write_transactions`
supplies them on the way out, and :class:`X12ModelWriter` does the same as a
context manager, the mirror image of :class:`X12ModelReader`.
"""

import datetime
import logging
import os
import re
from dataclasses import dataclass, field
from io import StringIO, TextIOBase
from pathlib import Path
from typing import (
    Any,
    Dict,
    Iterable,
    Iterator,
    List,
    Optional,
    TextIO,
    Tuple,
    Union,
)

from pydantic import ValidationError

from .config import IsaDelimiters, TransactionSetVersionIds, get_config
from .models import X12Delimiters, X12SegmentGroup, X12SegmentName
from .parsing import (
    X12LostSegmentsException,
    X12ParseException,
    X12Parser,
    X12UnsupportedException,
    create_parser,
)
from .support import _path_as_read, is_x12_data, is_x12_file

logger = logging.getLogger(__name__)

#: Transaction set code -> GS01 functional identifier code.
FUNCTIONAL_IDENTIFIER_CODES: Dict[str, str] = {
    "270": "HS",
    "271": "HB",
    "276": "HR",
    "277": "HN",
    "834": "BE",
    "835": "HP",
    "837": "HC",
    "999": "FA",
}


class X12SegmentReader:
    """
    Streams segments from a X12 message or file.

    with X12Reader(x12_data) as r:
       for segment_name, segment_fields in r.segments():
          # do something interesting

    Segments are streamed in order received using a buffered generator function.
    Buffer size is configured using the config/env variable X12_READER_BUFFER_SIZE (default = 1MB).
    """

    def __init__(
        self,
        x12_input: str,
        *,
        allow_paths: bool = True,
        _check_characters: bool = True,
    ) -> None:
        """
        Initializes the X12SegmentReader with a x12 input.
        The x12 input may be a message payload or a path to a x12 file.

        :param x12_input: The X12 Message or a path to a X12 file
        :param allow_paths: Read ``x12_input`` as a file path when it names an
            X12 file. Pass ``False`` whenever the input comes from someone
            else (an upload, a request, an AI assistant), so it is only ever
            treated as X12 text and cannot make the reader open a file on
            this machine.
        """

        self._x12_input: str = x12_input
        self._allow_paths: bool = allow_paths
        # The 999 builder reads without the character check, so it can reject
        # the set the X12 way (IK4 code 6) instead of refusing the file.
        self._check_characters: bool = _check_characters

        # set in __enter__
        self._buffer_size: Optional[int] = None
        self._x12_stream: Optional[TextIOBase] = None
        self.delimiters: Optional[X12Delimiters] = None

    def _parse_isa_segment(self) -> Dict:
        """
        Parses fields from the ISA segment to set delimiters/instance attributes.
        The ISA segment is conveyed in the first 106 characters of the transmission.
        :return: The message delimiters as a dict
        """
        self._x12_stream.seek(0)

        isa_segment: str = self._x12_stream.read(IsaDelimiters.SEGMENT_LENGTH)
        if len(isa_segment) < IsaDelimiters.SEGMENT_LENGTH:
            raise ValueError(
                "the ISA segment is incomplete: it is fixed-width, "
                f"{IsaDelimiters.SEGMENT_LENGTH} characters with its terminator"
            )

        return {
            "element_separator": isa_segment[IsaDelimiters.ELEMENT_SEPARATOR],
            "repetition_separator": isa_segment[IsaDelimiters.REPETITION_SEPARATOR],
            "segment_terminator": isa_segment[IsaDelimiters.SEGMENT_TERMINATOR],
            "component_separator": isa_segment[IsaDelimiters.COMPONENT_SEPARATOR],
        }

    def __enter__(self) -> "X12SegmentReader":
        """
        Initializes the X12 Stream and parses messages delimiters from the ISA segment.

        :return: The X12SegmentReader instance
        :raise: ValueError if the x12 input is invalid
        """
        if self._allow_paths and is_x12_file(self._x12_input):
            self._x12_stream = open(_path_as_read(self._x12_input), "r")
        elif isinstance(self._x12_input, str) and is_x12_data(self._x12_input.lstrip()):
            # as check() does: whitespace before the ISA is not part of the message
            self._x12_stream = StringIO(self._x12_input.lstrip())
        elif not self._allow_paths:
            raise ValueError(
                "expected X12 text beginning with ISA; file paths are not read "
                "(allow_paths=False)"
            )
        else:
            msg = f"Invalid x12_input {type(self._x12_input)}. Expecting string or file path"
            raise ValueError(msg)

        self._buffer_size: int = get_config().x12_reader_buffer_size

        self._x12_stream.seek(0)
        if not self._x12_stream.read(IsaDelimiters.SEGMENT_LENGTH):
            raise ValueError("Invalid X12Stream. Unable to read ISA Segment.")

        delimiters: Dict = self._parse_isa_segment()
        self.delimiters = X12Delimiters(**delimiters)
        self._invisible = _invisible_characters(self.delimiters)
        self._refuse_data_repetition_separator()

        return self

    def _refuse_data_repetition_separator(self) -> None:
        """
        From version 00501 ISA11 is the repetition separator, so like the
        other delimiters it must not be a letter, digit or space: one would
        split ordinary values (EQ01 30 read as 3 and an empty repeat). In 4010
        ISA11 is the standards identifier, usually U, which is not a delimiter.
        """
        self._x12_stream.seek(0)
        isa = self._x12_stream.read(IsaDelimiters.SEGMENT_LENGTH)
        fields = isa.split(self.delimiters.element_separator)
        version = fields[12] if len(fields) > 12 else ""
        repetition = self.delimiters.repetition_separator
        if (
            version.isdigit()
            and version >= "00501"
            and (repetition.isalnum() or repetition.isspace())
        ):
            raise ValueError(
                "the repetition separator (ISA11) must not be a letter, digit "
                "or space in version 00501 and later"
            )

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """
        Closes the X12SegmentReader's X12 Stream and sets instance attributes to None

        :param exc_type: Exception Type
        :param exc_val: Exception Value
        :param exc_tb: Exception traceback
        """
        if not self._x12_stream.closed:
            self._x12_stream.close()

        self.delimiters = None
        self._x12_input = None

    def segments(self) -> Iterator[Tuple[str, List[str]]]:
        """
        Iterator function used to return X12 models from the underlying X12 stream.
        The read buffer size may be configured using X12_READER_BUFFER_SIZE.

        :return: Iterator containing segment name and segment fields.
        """
        terminator = self.delimiters.segment_terminator
        element_separator = self.delimiters.element_separator
        # Line breaks between segments are layout, not data: CRLF and LF
        # around a segment are removed, except a character that is itself
        # the segment terminator (some senders end segments with a
        # newline). A line break inside a segment would change a value if
        # removed, so it is refused instead.
        layout = "".join(c for c in ("\r", "\n") if c != terminator)

        self._x12_stream.seek(0)
        while True:
            buffer: str = self._x12_stream.read(self._buffer_size)

            if not buffer:
                break

            if buffer[-1] != terminator:
                # A segment crosses the buffer boundary: read further chunks
                # into a list and join once, stopping right after the first
                # terminator (rewinding anything read past it) so stream
                # position matches reading up to the terminator.
                parts = [buffer]
                while True:
                    pos = self._x12_stream.tell()
                    # Read only what the rest of this segment needs. A whole
                    # extra buffer here would decode bytes past the segment,
                    # so a file that cannot be decoded further on would fail
                    # before the segments already in hand were yielded.
                    chunk = self._x12_stream.read(min(self._buffer_size, 256))
                    if not chunk:
                        buffer = "".join(parts)
                        break
                    idx = chunk.find(terminator)
                    if idx != -1:
                        end = idx + 1
                        parts.append(chunk[:end])
                        buffer = "".join(parts)
                        if end < len(chunk):
                            self._x12_stream.seek(pos)
                            self._x12_stream.read(end)
                        break
                    parts.append(chunk)

            for segment in buffer.split(terminator):
                segment = segment.strip(layout)
                if not segment:
                    continue
                if any(c in segment for c in layout):
                    raise X12ParseException(
                        "a line break inside a segment: X12 data elements "
                        "cannot hold line breaks"
                    )
                if self._check_characters and self._invisible.search(segment):
                    raise X12ParseException(
                        "a control or invisible formatting character inside a "
                        "segment: X12 data can't hold one, and it could hide text "
                        "from a reader (or an AI assistant)"
                    )
                segment_fields = segment.split(element_separator)
                yield (segment_fields[0].upper(), segment_fields)


# C0 and C1 controls, DEL, zero-width and bidirectional formatting
# characters, the byte order mark, and Unicode tag characters.
_INVISIBLE = (
    "\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2064"
    "\u2066-\u2069\ufeff\U000e0000-\U000e007f"
)


def _invisible_characters(delimiters: X12Delimiters) -> "re.Pattern":
    """
    The characters a segment's data must not hold: controls and invisible
    formatting, except those the interchange uses as delimiters (some senders
    use the ASCII separator controls 0x1C to 0x1F).
    """
    allowed = {
        delimiters.element_separator,
        delimiters.component_separator,
        delimiters.repetition_separator,
    }
    pattern = f"[{_INVISIBLE}]"
    if allowed & set(map(chr, range(0x20))):
        excluded = "".join(re.escape(c) for c in allowed)
        pattern = f"(?![{excluded}])[{_INVISIBLE}]"
    return re.compile(pattern)


@dataclass
class TransactionFailure:
    """
    A transaction set that could not be read, from
    :meth:`X12ModelReader.lenient_models`.

    ``index`` is the set's position in the interchange, counting from 1, and
    ``control_number`` its ST02 when that is a plain code. ``error`` says what
    failed; its message names no file content. When the set was read to its
    SE but its model failed (validation, or segments it could not place),
    ``data`` holds the set's parsed records and ``model_class`` its model, so
    a caller can recover the parts that are valid; otherwise both are None.
    """

    index: int
    control_number: Optional[str]
    error: Exception
    data: Optional[Dict[str, Any]] = None
    model_class: Optional[type] = None
    #: segments read for the set, ST to SE, or None where they were not counted
    segments_read: Optional[int] = field(default=None, repr=False)


def _shown_control(value: Optional[str]) -> Optional[str]:
    """ST02 for a report, when it is a plain code."""
    if value and re.fullmatch(r"[A-Za-z0-9]{1,9}", value):
        return value
    return None


def _field(segment_fields: List[str], index: int) -> str:
    """An element of a control segment, or "" when the segment is too short."""
    return segment_fields[index].strip() if len(segment_fields) > index else ""


def _is_date(value: str) -> bool:
    """A real CCYYMMDD date in ASCII digits."""
    if not re.fullmatch(r"[0-9]{8}", value):
        return False
    try:
        datetime.datetime.strptime(value, "%Y%m%d")
    except ValueError:
        return False
    return True


class _EnvelopeCheck:
    """
    Follows the ISA/GS/ST/SE/GE/IEA envelope as segments stream past, and
    refuses input that would otherwise lose a transaction set without saying
    so.

    Refused, with an X12ParseException that names no file content:

    - a segment outside any transaction set (before ST, or between SE and the
      next ST, GE or IEA);
    - an ST, GE, IEA or the end of input while a transaction set is still
      open (its SE never came, so the set would be dropped);
    - anything after the IEA, outside any interchange;
    - an SE02 that is not the set's ST02, and two sets in one group with the
      same ST02;
    - a GS before the previous group's GE, or an ISA before the previous IEA;
    - a GE whose count (GE01) is not the number of sets in the group, or
      whose control number (GE02) is not the group's GS06;
    - an IEA whose count (IEA01) is not the number of groups, or whose control
      number (IEA02) is not the ISA13;
    - input that ends before the GE or IEA it opened.

    A file with no GS is still read (the reader falls back to ST03 for the
    version); its sets are then checked without group counts.
    """

    def __init__(self) -> None:
        self.in_interchange = False
        self.in_group = False
        self.open_set = False
        self.seen_isa = False
        self.isa_control = ""
        self.gs_control = ""
        self.st_control = ""
        self.group_controls: set = set()
        self.groups = 0
        self.sets = 0

    @staticmethod
    def _refuse(message: str) -> None:
        raise X12ParseException(f"envelope: {message}")

    def see(self, segment_name: str, segment_fields: List[str]) -> None:
        """Checks one segment against the envelope state, before it is parsed."""
        if self.seen_isa and not self.in_interchange and segment_name != "ISA":
            self._refuse(
                "a segment comes after the interchange's IEA, outside any interchange"
            )
        if segment_name == X12SegmentName.ISA:
            if self.in_interchange:
                self._refuse("an ISA segment comes before the previous IEA")
            self.seen_isa = True
            self.in_interchange = True
            self.isa_control = _field(segment_fields, 13)
            self.groups = 0
        elif segment_name == X12SegmentName.GS:
            if self.open_set:
                self._refuse("a GS segment comes before the open set's SE")
            if self.in_group:
                self._refuse("a GS segment comes before the previous GE")
            self.in_group = True
            if not _is_date(_field(segment_fields, 4)):
                self._refuse("GS04 is not a date (CCYYMMDD)")
            self.gs_control = _field(segment_fields, 6)
            self.group_controls = set()
            self.groups += 1
            self.sets = 0
        elif segment_name == X12SegmentName.GE:
            if self.open_set:
                self._refuse(
                    "the functional group ends (GE) while a transaction set has "
                    "no SE, so that set would be lost"
                )
            if not self.in_group:
                self._refuse("a GE segment has no GS")
            if _field(segment_fields, 1) != str(self.sets):
                self._refuse(
                    f"GE01 does not match the {self.sets} transaction set"
                    f"{'s' if self.sets != 1 else ''} in the group"
                )
            if _field(segment_fields, 2) != self.gs_control:
                self._refuse("GE02 does not match the group's GS06")
            self.in_group = False
        elif segment_name == X12SegmentName.IEA:
            if self.open_set:
                self._refuse(
                    "the interchange ends (IEA) while a transaction set has no "
                    "SE, so that set would be lost"
                )
            if self.in_group:
                self._refuse("the interchange ends (IEA) before the group's GE")
            if _field(segment_fields, 1) != str(self.groups):
                self._refuse(
                    f"IEA01 does not match the {self.groups} functional group"
                    f"{'s' if self.groups != 1 else ''} in the interchange"
                )
            if _field(segment_fields, 2) != self.isa_control:
                self._refuse("IEA02 does not match the ISA13")
            self.in_interchange = False
        elif segment_name == X12SegmentName.ST:
            if self.open_set:
                self._refuse(
                    "an ST segment comes before the previous set's SE, so that "
                    "set would be lost"
                )
            self.st_control = _field(segment_fields, 2)
            if self.st_control in self.group_controls:
                self._refuse(
                    "two transaction sets in one group have the same control "
                    "number (ST02)"
                )
            self.group_controls.add(self.st_control)
            self.open_set = True
        elif segment_name == "SE" and self.open_set:
            if _field(segment_fields, 2) != self.st_control:
                self._refuse("SE02 does not match the set's ST02")
        elif not self.open_set:
            self._refuse("a segment comes outside any transaction set (ST to SE)")

    def closed_set(self) -> None:
        """Records that the open set's SE was read and its model built."""
        self.open_set = False
        self.sets += 1

    def finish(self) -> None:
        """Checks that the input did not end inside a set, group or interchange."""
        if self.open_set:
            self._refuse(
                "the input ends inside a transaction set (no SE), so that set "
                "would be lost"
            )
        if self.in_group:
            self._refuse("the input ends before the functional group's GE")
        if self.in_interchange:
            self._refuse("the input ends before the interchange's IEA")


class X12ModelReader:
    """
    The X12ModelReader parses X12 segments into transactional models.
    Data is buffered using a X12SegmentReader.

    with X12ModelReader(x12_data) as r:
       for model in r.model():
          # do something interesting
    """

    def __init__(
        self,
        x12_input: str,
        output_delimiters: bool = False,
        *,
        allow_paths: bool = True,
    ) -> None:
        """
        Initializes the X12ModelReader with a x12_input.
        The x12 input may be a message payload or a path to a x12 file.

        :param x12_input: The X12 Message or a path to a X12 file
        :param output_delimiters: Set to True to include delimiter metadata in the model with each segment.
            Defaults to False
        :param allow_paths: Read ``x12_input`` as a file path when it names an
            X12 file. Pass ``False`` for input from someone else, so it is only
            ever treated as X12 text.
        """
        self._x12_segment_reader: X12SegmentReader = X12SegmentReader(
            x12_input, allow_paths=allow_paths
        )
        self.output_delimiters = output_delimiters

    def __enter__(self) -> "X12ModelReader":
        """
        Initializes the X12 Stream.

        :return: The X12ModelReader instance
        """
        self._x12_segment_reader.__enter__()
        return self

    def _is_control_segment(self, segment_name) -> bool:
        """
        Returns True if the segment_name is a control segment.

        :param segment_name: The segment name
        :return: True if the segment is a control segment, otherwise False.
        """
        return segment_name in (
            X12SegmentName.ISA,
            X12SegmentName.GS,
            X12SegmentName.GE,
            X12SegmentName.IEA,
        )

    def _is_group_header(self, segment_name) -> bool:
        """
        Returns True if the segment_name is the functional group header segment

        :param segment_name: The segment name
        :return: True if the segment is the functional groupheader, otherwise False.
        """
        return segment_name == X12SegmentName.GS

    def _is_transaction_header(self, segment_name) -> bool:
        """
        Returns True if the segment_name is the transaction set header segment.

        :param segment_name: The segment name
        :return: True if the segment is the transaction set header, otherwise False.
        """
        return segment_name == X12SegmentName.ST

    def models(self) -> Iterator[X12SegmentGroup]:
        """
        Creates a stream of X12 models from a X12 segment stream.
        The stream returns transaction specific implementations of the X12SegmentGroup base class.

        :return: X12SegmentGroup model iterator
        """
        yield from self._stream(lenient=False)

    def lenient_models(self) -> Iterator[Union[X12SegmentGroup, "TransactionFailure"]]:
        """
        Like :meth:`models`, but a transaction set that fails is reported as a
        :class:`TransactionFailure` and reading carries on with the next set,
        instead of stopping at the first error.

        Envelope problems (a missing SE, wrong GE or IEA counts, data after the
        IEA, a line break or hidden character inside a segment) still raise:
        the file as a whole can't be trusted then. A failure keeps the set's
        records when they were all read, so a caller can recover its valid
        parts; one that does must first compare ``segments_read`` with the
        segments in ``data`` (a repeated block can replace an earlier one), and
        then check that each part holds every segment read for it (see
        :func:`x12sdk.tables.read_lines`).
        """
        yield from self._stream(lenient=True)

    def _stream(self, lenient: bool) -> Iterator[Any]:
        version: Optional[str] = None
        transaction_code: Optional[str] = None
        envelope = _EnvelopeCheck()
        parser: Optional[X12Parser] = None
        index = 0
        control: Optional[str] = None
        pending: Optional[TransactionFailure] = None

        for segment_name, segment_fields in self._x12_segment_reader.segments():
            envelope.see(segment_name, segment_fields)

            if self._is_group_header(segment_name):
                version = _field(
                    segment_fields, TransactionSetVersionIds.IMPLEMENTATION_VERSION
                )

            if self._is_control_segment(segment_name):
                continue

            if self._is_transaction_header(segment_name):
                index += 1
                control = _field(segment_fields, 2)
                pending = None

            if pending is not None:
                # the rest of a failed set, up to its SE
                if segment_name == "SE":
                    envelope.closed_set()
                    yield pending
                    pending = None
                continue

            try:
                if self._is_transaction_header(segment_name):
                    transaction_code = _field(
                        segment_fields, TransactionSetVersionIds.TRANSACTION_SET_CODE
                    )
                    if not version:
                        version = _field(
                            segment_fields,
                            TransactionSetVersionIds.FALLBACK_IMPLEMENTATION_VERSION,
                        )
                    parser = create_parser(
                        transaction_code, version, self._x12_segment_reader.delimiters
                    )

                model: X12SegmentGroup = parser.parse(
                    segment_name, segment_fields, self.output_delimiters
                )
            except X12LostSegmentsException as error:
                if not lenient:
                    raise
                envelope.closed_set()
                # the records are kept so a caller can recover the parts that
                # hold every segment read for them (and only those)
                yield TransactionFailure(
                    index,
                    _shown_control(control),
                    error,
                    data=parser._context.transaction_data,
                    model_class=parser._transaction_model,
                    segments_read=parser._received,
                )
                continue
            except ValidationError as error:
                # raised when the set closes: its records are still in the
                # parser, so a caller can recover the parts that are valid
                if not lenient:
                    raise
                envelope.closed_set()
                yield TransactionFailure(
                    index,
                    _shown_control(control),
                    error,
                    data=parser._context.transaction_data,
                    model_class=parser._transaction_model,
                    segments_read=parser._received,
                )
                continue
            except (X12ParseException, KeyError, ValueError, IndexError) as error:
                if isinstance(error, KeyError) and not isinstance(
                    error, X12ParseException
                ):
                    # An unsupported set, version or segment. The messages
                    # these raise name no file content (see create_parser and
                    # _lookup_segment_model), so they are kept.
                    detail = error.args[0] if error.args else "unsupported input"
                    error = X12UnsupportedException(str(detail))
                    if not lenient:
                        raise error from None
                elif not lenient:
                    raise
                pending = TransactionFailure(index, _shown_control(control), error)
                if segment_name == "SE":
                    envelope.closed_set()
                    yield pending
                    pending = None
                continue
            if model:
                envelope.closed_set()
                yield model

        envelope.finish()

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """
        Exits the X12ModelReader and releases resources

        :param exc_type: Exception Type
        :param exc_val: Exception Value
        :param exc_tb: Exception traceback
        """
        self._x12_segment_reader.__exit__(exc_type, exc_val, exc_tb)


def _transaction_identity(transaction: X12SegmentGroup) -> Tuple[str, str]:
    """
    Returns ``(transaction_set_code, implementation_version)`` for a model.

    The transaction package encodes both, e.g. ``x12sdk.v5010.x12_835_005010X221A1``
    yields ``("835", "005010X221A1")``. That is more reliable than reading ST03,
    which is optional on some transaction sets (the 835 among them).
    """
    for part in type(transaction).__module__.split("."):
        if part.startswith("x12_"):
            _, code, version = part.split("_", 2)
            return code, version
    raise ValueError(
        f"Cannot determine the transaction set of {type(transaction).__name__}; "
        "it does not live in an x12_<code>_<version> package."
    )


def _is_transaction_set(model: object) -> bool:
    """
    True for a whole transaction set model, as opposed to one of its segments or
    loops, which also subclass X12SegmentGroup and also live in the x12_<code>
    package. Transaction sets are the classes defined in a ``transaction_set``
    module; everything else in the package is a part of one.
    """
    return isinstance(model, X12SegmentGroup) and type(model).__module__.endswith(
        ".transaction_set"
    )


def _interchange_id(value: str, field: str) -> str:
    """
    Validates an interchange id and pads it to the 15 characters ISA requires.

    The same value also becomes the GS application code, which the standard
    bounds at 2 to 15 characters. Checking both here gives a message that names
    the argument, rather than a validation error about a GS field the caller
    never mentioned.
    """
    stripped = value.strip()
    if not 2 <= len(stripped) <= 15:
        raise ValueError(f"{field} must be 2 to 15 characters, got {len(stripped)}")
    return stripped.ljust(15)


def write_transactions(
    transactions: Iterable[X12SegmentGroup],
    *,
    sender_id: str,
    receiver_id: str,
    sender_qualifier: str = "30",
    receiver_qualifier: str = "30",
    interchange_control_number: str = "000000001",
    group_control_number: str = "1",
    created: Optional[datetime.datetime] = None,
    usage_indicator: str = "T",
    path: Optional[str] = None,
) -> str:
    """
    Writes transaction models as a complete X12 interchange.

    Transaction models cover ST through SE; this adds the ISA/IEA interchange
    and GS/GE functional group envelopes around them. Consecutive transactions
    of the same type share a functional group, so a mixed list produces one
    group per run of like transactions.

    Control numbers are kept consistent for you: IEA02 matches ISA13 and GE02
    matches GS06, and both counts reflect what was actually written.

    :param transactions: Transaction set models, e.g. from :class:`X12ModelReader`.
    :param sender_id: ISA06 interchange sender id, padded to 15 characters.
    :param receiver_id: ISA08 interchange receiver id, padded to 15 characters.
    :param sender_qualifier: ISA05, defaults to ``30`` (US federal tax id).
    :param receiver_qualifier: ISA07, defaults to ``30``.
    :param interchange_control_number: ISA13/IEA02, padded to 9 digits.
    :param group_control_number: GS06/GE02 for the first group; later groups increment.
    :param created: Timestamp for ISA09/10 and GS04/05. Defaults to now.
    :param usage_indicator: ISA15, ``T`` for test or ``P`` for production.
    :param path: Optional file to write to. The interchange is returned either way.
    :return: The complete X12 interchange.
    :raises ValueError: if a transaction's type cannot be determined, or an
        interchange id is not 2 to 15 characters.
    """
    from .v5010.segments import GeSegment, GsSegment, IeaSegment, IsaSegment

    transactions = list(transactions)
    if not transactions:
        raise ValueError("write_transactions requires at least one transaction")

    created = created or datetime.datetime.now()

    # group consecutive transactions of the same type into one functional group
    groups: List[Tuple[str, str, List[X12SegmentGroup]]] = []
    for transaction in transactions:
        code, version = _transaction_identity(transaction)
        if groups and groups[-1][0] == code and groups[-1][1] == version:
            groups[-1][2].append(transaction)
        else:
            groups.append((code, version, [transaction]))

    isa = IsaSegment(
        authorization_information_qualifier="00",
        authorization_information=" " * 10,
        security_information_qualifier="00",
        security_information=" " * 10,
        interchange_sender_qualifier=sender_qualifier,
        interchange_sender_id=_interchange_id(sender_id, "sender_id"),
        interchange_receiver_qualifier=receiver_qualifier,
        interchange_receiver_id=_interchange_id(receiver_id, "receiver_id"),
        interchange_date=created.strftime("%y%m%d"),
        interchange_time=created.strftime("%H%M"),
        repetition_separator="^",
        interchange_control_version_number="00501",
        interchange_control_number=interchange_control_number.zfill(9),
        acknowledgment_requested="0",
        interchange_usage_indicator=usage_indicator,
        component_element_separator=":",
    )

    chunks: List[str] = [isa.x12()]

    for index, (code, version, members) in enumerate(groups):
        if code not in FUNCTIONAL_IDENTIFIER_CODES:
            raise ValueError(
                f"No functional identifier code known for transaction set {code}"
            )
        control_number = str(int(group_control_number) + index)
        chunks.append(
            GsSegment(
                functional_identifier_code=FUNCTIONAL_IDENTIFIER_CODES[code],
                application_sender_code=sender_id.strip(),
                application_receiver_code=receiver_id.strip(),
                functional_group_creation_date=created.strftime("%Y%m%d"),
                functional_group_creation_time=created.strftime("%H%M"),
                group_control_number=control_number,
                responsible_agency_code="X",
                version_identifier_code=version,
            ).x12()
        )
        chunks.extend(member.x12() for member in members)
        chunks.append(
            GeSegment(
                number_of_transaction_sets_included=len(members),
                group_control_number=control_number,
            ).x12()
        )

    chunks.append(
        IeaSegment(
            number_of_included_functional_groups=len(groups),
            interchange_control_number=interchange_control_number.zfill(9),
        ).x12()
    )

    interchange = "\n".join(chunks)

    if path is not None:
        Path(path).write_text(interchange)

    return interchange


class X12ModelWriter:
    """
    Collects transaction models and writes them out as one X12 interchange.

    The mirror image of :class:`X12ModelReader`: where the reader yields models
    from a file, the writer takes models and produces a file.

        with X12ModelReader("in.835") as reader, X12ModelWriter(
            "out.835", sender_id="SENDERID", receiver_id="RECEIVERID"
        ) as writer:
            for model in reader.models():
                writer.write(model)

    The interchange is assembled and written when the ``with`` block exits
    normally, through :func:`write_transactions`, so the envelopes and control
    numbers follow the same rules. If the block raises, nothing is written: a
    half-built interchange never reaches disk. The result is also kept on
    :attr:`interchange` after closing.
    """

    def __init__(
        self,
        destination: Union[str, "os.PathLike[str]", TextIO, None] = None,
        *,
        sender_id: str,
        receiver_id: str,
        sender_qualifier: str = "30",
        receiver_qualifier: str = "30",
        interchange_control_number: str = "000000001",
        group_control_number: str = "1",
        created: Optional[datetime.datetime] = None,
        usage_indicator: str = "T",
    ) -> None:
        """
        Initializes the writer with where to write and how to fill the envelopes.

        :param destination: A file path, an open text stream, or ``None`` to
            only build the interchange and keep it on :attr:`interchange`.
        :param sender_id: ISA06 interchange sender id, padded to 15 characters.
        :param receiver_id: ISA08 interchange receiver id, padded to 15 characters.
        :param sender_qualifier: ISA05, defaults to ``30`` (US federal tax id).
        :param receiver_qualifier: ISA07, defaults to ``30``.
        :param interchange_control_number: ISA13/IEA02, padded to 9 digits.
        :param group_control_number: GS06/GE02 for the first group; later groups increment.
        :param created: Timestamp for ISA09/10 and GS04/05. Defaults to now, at close.
        :param usage_indicator: ISA15, ``T`` for test or ``P`` for production.
        """
        self._destination = destination
        self._envelope = dict(
            sender_id=sender_id,
            receiver_id=receiver_id,
            sender_qualifier=sender_qualifier,
            receiver_qualifier=receiver_qualifier,
            interchange_control_number=interchange_control_number,
            group_control_number=group_control_number,
            created=created,
            usage_indicator=usage_indicator,
        )
        self._transactions: List[X12SegmentGroup] = []
        #: The complete interchange, set when the writer closes.
        self.interchange: Optional[str] = None

    def __enter__(self) -> "X12ModelWriter":
        return self

    def write(self, transaction: X12SegmentGroup) -> None:
        """
        Adds a transaction set model to the interchange.

        :param transaction: A transaction model, e.g. from :class:`X12ModelReader`
            or ``x12sdk.generate``.
        :raises ValueError: if the model is not a transaction set, so the error
            points at the offending ``write`` rather than at the close.
        """
        if not _is_transaction_set(transaction):
            raise ValueError(
                f"{type(transaction).__name__} is not a transaction set model; "
                "write() takes the models X12ModelReader.models() yields, not "
                "their segments or loops"
            )
        _transaction_identity(transaction)
        self._transactions.append(transaction)

    def write_all(self, transactions: Iterable[X12SegmentGroup]) -> None:
        """
        Adds each transaction in turn.

        :param transactions: Transaction set models.
        """
        for transaction in transactions:
            self.write(transaction)

    def __len__(self) -> int:
        """:return: The number of transactions written so far."""
        return len(self._transactions)

    def close(self) -> str:
        """
        Assembles the interchange and writes it to the destination.

        Called for you when a ``with`` block exits normally; call it yourself
        when not using ``with``.

        :return: The complete X12 interchange.
        :raises ValueError: if nothing was written, or an interchange id is not
            2 to 15 characters.
        """
        interchange = write_transactions(self._transactions, **self._envelope)
        destination = self._destination
        if destination is None:
            pass
        elif hasattr(destination, "write"):
            destination.write(interchange)
        else:
            Path(destination).write_text(interchange)
        self.interchange = interchange
        return interchange

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """
        Writes the interchange if the block completed without an exception.

        :param exc_type: Exception Type
        :param exc_val: Exception Value
        :param exc_tb: Exception traceback
        """
        if exc_type is None:
            self.close()
