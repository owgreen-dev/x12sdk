"""
Acknowledgments for a received interchange: the TA1 and the 999.

A receiver answers an interchange at two levels. The TA1 answers the envelope
(ISA to IEA): could it be read, and do its control numbers and counts agree?
The 999 answers each functional group in it: which transaction sets were
accepted, and for a rejected set, which segments and elements are in error.

```python
from x12sdk.acknowledge import acknowledge_999, acknowledge_ta1

ack = acknowledge_999(claims)   # one 999 per functional group received
ta1 = acknowledge_ta1(claims)   # TA1 ... A*000 when the envelope is sound
```

Each transaction set is checked on its own, so one bad set does not hide the
others. The checks are the library's: every model validator that runs when a
set is read. An error the validator can place on an element becomes an IK3
(the segment, its position counting ST as 1, and its loop) with an IK4 (the
element's position and why); a required segment that is absent becomes an
IK3 alone. A rule that spans segments, such as a claim total that does not
match its lines, rejects the set without an IK3, since no one segment or
element is at fault. For an 837, an IK3 inside a claim also names the claim
by its CLM01, as receivers do, so the sender can find it.

The acknowledgments never copy a rejected value (IK404 is not used), and do
not carry data element numbers (IK402), which come from the X12 dictionary.
"""

from __future__ import annotations

import datetime
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from pydantic import ValidationError

from .io import X12SegmentReader, _invisible_characters, write_transactions
from .models import X12SegmentGroup
from .parsing import (
    X12LostSegmentsException,
    X12ParseException,
    X12Parser,
    _segment_group,
    create_parser,
)
from .support import (
    X12_IMPLEMENTATION_VERSIONS,
    count_segments,
    get_latest_implementation_version,
)

__all__ = ["acknowledge_999", "acknowledge_ta1"]

#: The 999's own implementation guide, written in GS08 and ST03.
IMPLEMENTATION_999 = "005010X231A1"

#: The field that names a business unit in CTX01, by transaction set.
#: Only the 837's (the claim, CLM01) is filled in today.
_BUSINESS_UNIT = {"837": ("CLM01", "clm_segment", "patient_control_number")}

#: Pydantic error type -> IK403 element error code.
_ELEMENT_ERROR = {
    "missing": "1",
    "extra_forbidden": "3",
    "string_too_short": "4",
    "string_too_long": "5",
    "string_pattern_mismatch": "6",
    "decimal_parsing": "6",
    "decimal_type": "6",
    "int_parsing": "6",
    "float_parsing": "6",
    "enum": "7",
    "literal_error": "7",
    "date_parsing": "8",
    "date_from_datetime_parsing": "8",
    "datetime_parsing": "8",
    "datetime_from_date_parsing": "8",
    "time_parsing": "9",
    "too_long": "12",
    "too_short": "I11",
}

_NUMBER = re.compile(r"[0-9]+")
_SEGMENT_ID = re.compile(r"[A-Z][A-Z0-9]{1,2}")


# --------------------------------------------------------------------------
# Reading the interchange into envelopes
# --------------------------------------------------------------------------


@dataclass
class _Set:
    st: List[str]
    segments: List[Tuple[str, List[str]]] = field(default_factory=list)
    se: Optional[List[str]] = None


@dataclass
class _Group:
    gs: List[str]
    sets: List[_Set] = field(default_factory=list)
    ge: Optional[List[str]] = None
    #: Segments inside the group but outside any transaction set (between
    #: an SE and the next ST or the GE). The group is rejected for them.
    misplaced: int = 0


@dataclass
class _Interchange:
    isa: List[str]
    groups: List[_Group] = field(default_factory=list)
    iea: Optional[List[str]] = None
    #: Segments the envelopes cannot place: ST outside a group, data outside
    #: a transaction set, GS inside a group, and so on.
    misplaced: int = 0
    delimiters: Any = None


def _read(source: str, allow_paths: bool) -> _Interchange:
    """Splits an interchange into its groups and transaction sets."""
    with X12SegmentReader(
        source, allow_paths=allow_paths, _check_characters=False
    ) as reader:
        try:
            # Every segment is kept, including one with no identifier: it is
            # data the envelope must account for, not something to drop.
            segments = list(reader.segments())
        except X12ParseException as error:
            # unreadable below the envelope (a line break inside a segment)
            raise ValueError(f"not a readable X12 interchange: {error}") from error
        delimiters = reader.delimiters
    if not segments or segments[0][0] != "ISA":
        raise ValueError("not an X12 interchange: X12 begins with an ISA segment")
    interchange = _Interchange(isa=segments[0][1])
    interchange.delimiters = delimiters
    group: Optional[_Group] = None
    current: Optional[_Set] = None
    for name, fields in segments[1:]:
        if interchange.iea is not None:
            interchange.misplaced += 1
        elif name == "IEA":
            interchange.iea = fields
        elif name == "GS":
            if group is not None:
                interchange.misplaced += 1
            group = _Group(gs=fields)
            interchange.groups.append(group)
            current = None
        elif name == "GE":
            if group is None:
                interchange.misplaced += 1
            else:
                group.ge = fields
                group = None
            current = None
        elif name == "ST":
            if group is None:
                interchange.misplaced += 1
                current = None
                continue
            current = _Set(st=fields, segments=[(name, fields)])
            group.sets.append(current)
        elif current is None:
            interchange.misplaced += 1
            if group is not None:
                group.misplaced += 1
        else:
            current.segments.append((name, fields))
            if name == "SE":
                current.se = fields
                current = None
    return interchange


def _element(fields: Sequence[str], position: int) -> Optional[str]:
    return fields[position] if position < len(fields) else None


# --------------------------------------------------------------------------
# TA1: the envelope
# --------------------------------------------------------------------------


def _valid_date(value: Optional[str]) -> bool:
    try:
        datetime.datetime.strptime(value or "", "%y%m%d")
    except ValueError:
        return False
    return bool(re.fullmatch(r"[0-9]{6}", value or ""))


def _valid_time(value: Optional[str]) -> bool:
    try:
        datetime.datetime.strptime(value or "", "%H%M")
    except ValueError:
        return False
    return bool(re.fullmatch(r"[0-9]{4}", value or ""))


_QUALIFIER = re.compile(r"[A-Z0-9]{2}")


def _valid_id(value: Optional[str]) -> bool:
    """An ISA06 or ISA08: 15 characters, at least two of them not spaces."""
    return (
        value is not None
        and len(value) == 15
        and len(value.strip()) >= 2
        and _safe(value.strip())
    )


def _envelope_note(interchange: _Interchange) -> str:
    """The TA105 note code for the first envelope problem found, or 000."""
    isa = interchange.isa
    if len(isa) != 17:
        return "022"
    if not _QUALIFIER.fullmatch(isa[5]):
        return "005"
    if not _valid_id(isa[6]):
        return "006"
    if not _QUALIFIER.fullmatch(isa[7]):
        return "007"
    if not _valid_id(isa[8]):
        return "008"
    if isa[12] != "00501":
        return "017"
    if not re.fullmatch(r"[0-9]{9}", isa[13]):
        return "018"
    if not _valid_date(isa[9]):
        return "014"
    if not _valid_time(isa[10]):
        return "015"
    if isa[14] not in ("0", "1"):
        return "019"
    if isa[15] not in ("P", "T"):
        return "020"
    if interchange.iea is None:
        return "023"
    if _element(interchange.iea, 2) != isa[13]:
        return "001"
    if _element(interchange.iea, 1) != str(len(interchange.groups)):
        return "021"
    if interchange.misplaced or any(g.ge is None for g in interchange.groups):
        return "024"
    return "000"


def _answer_envelope(interchange: _Interchange) -> Dict[str, str]:
    """
    ISA fields for a reply: sender and receiver swapped. A received qualifier
    or ID that could not be written back as it is (wrong length, a delimiter
    of the reply, a control character) is replaced by a placeholder, so the
    reply can always be built, and the TA1 says what was wrong.
    """
    isa = interchange.isa

    def qualifier(position: int) -> str:
        value = _element(isa, position)
        return value if value and _QUALIFIER.fullmatch(value) else "ZZ"

    def identifier(position: int, fallback: str) -> str:
        value = _element(isa, position)
        return value.strip() if _valid_id(value) else fallback

    return {
        "sender_qualifier": qualifier(7),
        "sender_id": identifier(8, "RECEIVER"),
        "receiver_qualifier": qualifier(5),
        "receiver_id": identifier(6, "SENDER"),
        "usage_indicator": isa[15] if _element(isa, 15) in ("P", "T") else "T",
    }


def acknowledge_ta1(
    source: str,
    *,
    allow_paths: bool = True,
    interchange_control_number: str = "000000001",
    created: Optional[datetime.datetime] = None,
) -> str:
    """
    The TA1 interchange acknowledgment for a received interchange.

    TA104 is ``A`` with note ``000`` when the envelope is sound, and ``R``
    with the note code for the first problem found otherwise: ISA13 and IEA02
    differ (001), IEA01 does not count the groups (021), the file ends before
    IEA (023), a group has no GE or a segment sits outside its envelope (024),
    or an ISA element is invalid (005 to 008 for the sender and receiver
    qualifiers and IDs, 014 to 022 for the rest).

    Receivers usually send a TA1 only when ISA14 is 1 or the envelope is
    rejected; that choice is the caller's. The reply is its own interchange,
    ISA, TA1 and IEA, with no functional group, so IEA01 is 0.

    :param source: X12 text, or a path to a file when ``allow_paths``.
    :param allow_paths: Pass ``False`` for input from someone else.
    :param interchange_control_number: ISA13 / IEA02 of the reply.
    :param created: ISA09 / ISA10 of the reply. Defaults to now.
    :return: The TA1 interchange.
    :raises ValueError: if the source is not an X12 interchange.
    """
    from .v5010.segments import IsaSegment, Ta1Segment

    interchange = _read(source, allow_paths)
    note = _envelope_note(interchange)
    isa = interchange.isa
    ta1 = Ta1Segment(
        interchange_control_number=isa[13]
        if len(isa) > 13 and re.fullmatch(r"[0-9]{9}", isa[13])
        else "000000000",
        interchange_date=isa[9] if len(isa) > 9 and _valid_date(isa[9]) else "000000",
        interchange_time=isa[10] if len(isa) > 10 and _valid_time(isa[10]) else "0000",
        interchange_acknowledgment_code="A" if note == "000" else "R",
        interchange_note_code=note,
    )
    created = created or datetime.datetime.now()
    reply = _answer_envelope(interchange)
    control = interchange_control_number.zfill(9)
    header = IsaSegment(
        authorization_information_qualifier="00",
        authorization_information=" " * 10,
        security_information_qualifier="00",
        security_information=" " * 10,
        interchange_sender_qualifier=reply["sender_qualifier"],
        interchange_sender_id=reply["sender_id"].ljust(15),
        interchange_receiver_qualifier=reply["receiver_qualifier"],
        interchange_receiver_id=reply["receiver_id"].ljust(15),
        interchange_date=created.strftime("%y%m%d"),
        interchange_time=created.strftime("%H%M"),
        repetition_separator="^",
        interchange_control_version_number="00501",
        interchange_control_number=control,
        acknowledgment_requested="0",
        interchange_usage_indicator=reply["usage_indicator"],
        component_element_separator=":",
    )
    # IEA01 counts functional groups, and a TA1 reply has none.
    return "\n".join([header.x12(), ta1.x12(), f"IEA*0*{control}~"])


# --------------------------------------------------------------------------
# 999: the functional groups
# --------------------------------------------------------------------------


class _TrackingParser(X12Parser):
    """A transaction parser that remembers where each segment was."""

    def __init__(self, base: X12Parser) -> None:
        self.__dict__.update(base.__dict__)
        self.position = 0
        #: id(segment record) -> (position in the set, segment ID)
        self.positions: Dict[int, Tuple[int, str]] = {}
        #: every record read, kept alive so an id is never reused for another
        self.records: List[Dict] = []

    def _parse_segment(self, segment_name: str, segment_fields: List[str]) -> Dict:
        record = super()._parse_segment(segment_name, segment_fields)
        self.position += 1
        self.positions[id(record)] = (self.position, segment_name)
        self.records.append(record)
        return record


def _held_records(node: Any, model: Any, found: set) -> None:
    """
    Collects the ids of the segment records the model will hold: those under
    keys the loop's model has a field for. A record under any other key is
    ignored by the model, and one replaced by a later record is not there.
    """
    for key, value in node.items():
        if key not in model.model_fields:
            continue
        items = value if isinstance(value, list) else [value]
        if key.endswith("_segment"):
            found.update(id(item) for item in items)
            continue
        inner = _segment_group(model.model_fields[key].annotation)
        for item in items:
            if isinstance(item, dict) and inner is not None:
                _held_records(item, inner, found)


# the messages that name a segment in a loop with no place for it
_STRAY = re.compile(
    r"\b[A-Z0-9]{2,3} (inside loop \w+ is not allowed"
    r"|in the (header|footer) is not allowed"
    r"|inside the LS to LE envelope in loop \w+ is not allowed"
    r"|after LE in loop \w+: no segment may follow)"
    r"|\b\d+ other segments? could not be placed in the loops"
)


def _lost_segments(parser: "_TrackingParser") -> List[_SegmentError]:
    """
    The segments that were read but that the transaction model will not
    hold, as IK3 errors with code 2 (unexpected segment). Call only while the
    set's records are still in the parser context.
    """
    held: set = set()
    _held_records(parser._context.transaction_data, parser._transaction_model, held)
    lost = sorted(
        parser.positions[id(record)]
        for record in parser.records
        if id(record) not in held
    )
    return [_SegmentError(name, position, None, "2") for position, name in lost]


@dataclass
class _SegmentError:
    segment_id: str
    position: int
    loop: Optional[str]
    code: str
    #: (element position, component position or None, error code)
    elements: List[Tuple[int, Optional[int], str]] = field(default_factory=list)
    business_unit: Optional[Tuple[str, str]] = None
    #: The error is on the business unit's own field (an 837's CLM01), so
    #: its value is the rejected value and must not be written in a CTX.
    unit_in_error: bool = False


@dataclass
class _SetResult:
    code: str
    control_number: str
    implementation: Optional[str]
    accepted: bool
    set_errors: List[str] = field(default_factory=list)
    segment_errors: List[_SegmentError] = field(default_factory=list)
    #: (position, code) -> the error already in segment_errors, so merging
    #: stays linear in the number of errors
    by_position: Dict[Tuple[int, str], _SegmentError] = field(default_factory=dict)


def _loop_id(part: Any) -> Optional[str]:
    if isinstance(part, str) and part.startswith("loop_"):
        return part[len("loop_") :].upper()
    return None


def _positions_in(node: Any, positions: Dict[int, Tuple[int, str]]) -> List[int]:
    """Every segment position recorded under a loop record."""
    found = []
    if isinstance(node, dict):
        if id(node) in positions:
            found.append(positions[id(node)][0])
        for value in node.values():
            found += _positions_in(value, positions)
    elif isinstance(node, list):
        for value in node:
            found += _positions_in(value, positions)
    return found


def _group_model(model: Any, loc: Sequence[Any]) -> Any:
    """The loop (or transaction) model class at a location in the model."""
    for part in loc:
        if isinstance(part, int):
            continue
        model = _segment_group(model.model_fields[part].annotation)
    return model


def _element_code(error: Dict, annotation: Any) -> str:
    kind = error["type"]
    if kind in _ELEMENT_ERROR:
        return _ELEMENT_ERROR[kind]
    if kind == "value_error" and "date" in repr(annotation).lower():
        return "8"
    return "I12"


def _locate(
    parser: _TrackingParser, error: Dict, transaction_code: str
) -> Optional[_SegmentError]:
    """
    Turns one validation error into a segment error, or None when the error
    is about a loop or the whole set rather than a segment or element.
    """
    loc = error["loc"]
    node: Any = parser._context.transaction_data
    segment: Optional[Dict] = None
    rest: List[Any] = []
    loop: Optional[str] = None
    unit: Optional[Tuple[str, str]] = None
    unit_field = _BUSINESS_UNIT.get(transaction_code)
    for index, part in enumerate(loc):
        loop = _loop_id(part) or loop
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and isinstance(part, int) and part < len(node):
            node = node[part]
        else:
            rest = list(loc[index:])
            break
        if unit_field and isinstance(node, dict):
            record = node.get(unit_field[1])
            if isinstance(record, dict) and isinstance(record.get(unit_field[2]), str):
                unit = (unit_field[0], record[unit_field[2]])
        if isinstance(node, dict) and id(node) in parser.positions:
            segment, rest = node, list(loc[index + 1 :])
            break

    if segment is not None:
        position, segment_id = parser.positions[id(segment)]
        model = parser._lookup_segment_model(segment_id)
        names = [n for n in model.model_fields if n != "delimiters"]
        if not rest or rest[0] not in names:
            return None
        element = names.index(rest[0])
        component = rest[1] + 1 if len(rest) > 1 and isinstance(rest[1], int) else None
        code = _element_code(error, model.model_fields[rest[0]].annotation)
        return _SegmentError(
            segment_id=segment_id,
            position=position,
            loop=loop,
            code="8",
            elements=[(element, component, code)],
            business_unit=unit,
            unit_in_error=bool(
                unit_field
                and segment_id == unit_field[1][: -len("_segment")].upper()
                and rest[0] == unit_field[2]
            ),
        )

    # A required segment that is absent: the location ends at a *_segment
    # field of a loop record that exists.
    if (
        error["type"] == "missing"
        and len(rest) == 1
        and isinstance(rest[0], str)
        and rest[0].endswith("_segment")
        and isinstance(node, dict)
    ):
        # It belongs right after the segments and loops that come before it
        # in the loop's model, so its position is one past the last of them.
        order = list(_group_model(parser._transaction_model, loc[:-1]).model_fields)
        before = order[: order.index(rest[0])] if rest[0] in order else []
        earlier = _positions_in(
            [node[n] for n in before if n in node], parser.positions
        )
        inside = _positions_in(node, parser.positions)
        if earlier:
            position = max(earlier) + 1
        else:
            position = min(inside) if inside else parser.position
        return _SegmentError(
            segment_id=rest[0][: -len("_segment")].upper(),
            position=position,
            loop=loop,
            code="3",
            business_unit=unit,
        )
    return None


def _check_set(
    transaction: _Set, group_version: Optional[str], delimiters
) -> _SetResult:
    st = transaction.st
    code = _element(st, 1) or ""
    control = _element(st, 2) or ""
    implementation = _element(st, 3)
    result = _SetResult(
        code=code if re.fullmatch(r"[0-9]{3}", code) else "000",
        control_number=control if _copy(control, 4, 9) else "0000",
        # AK203 repeats ST03 only when it is a version the library knows, so
        # a set rejected for another reason never carries unchecked text
        implementation=implementation
        if implementation in X12_IMPLEMENTATION_VERSIONS
        else None,
        accepted=False,
    )
    if not re.fullmatch(r"[0-9]{3}", code):
        result.set_errors.append("6")
        return result
    if not _copy(control, 4, 9):
        result.set_errors.append("7")
        return result
    if transaction.se is None:
        result.set_errors.append("2")
        return result
    if _element(transaction.se, 2) != control:
        result.set_errors.append("3")
    if _element(transaction.se, 1) != str(len(transaction.segments)):
        result.set_errors.append("4")

    version = implementation or group_version
    try:
        get_latest_implementation_version(version)
    except KeyError:
        result.set_errors.append("I6")
        # the rejected value is not written back
        result.implementation = None
        return result
    try:
        parser = _TrackingParser(create_parser(code, version, delimiters))
    except KeyError:
        result.set_errors.insert(0, "1")
        return result

    invisible = _invisible_characters(delimiters)
    for name, fields in transaction.segments:
        # The segment being read is always the one after the last read, even
        # when reading it fails before the parser counts it.
        position = parser.position + 1
        bad = [i for i, value in enumerate(fields) if i and invisible.search(value)]
        if bad:
            # A control or invisible character: the element is in error (IK4
            # code 6, invalid character), and its value is never copied.
            current = parser._context.loop_name
            found = _SegmentError(
                name if _SEGMENT_ID.fullmatch(name) else "",
                position,
                _loop_id(getattr(current, "value", current)),
                "8",
            )
            found.elements.extend((i, None, "6") for i in bad)
            if found.segment_id:
                _merge(result, found)
            else:
                result.set_errors.append("5")
            break
        try:
            parser.parse(name, fields)
        # ValidationError is a ValueError, so it is caught first.
        except ValidationError as error:
            unplaced = []
            for detail in error.errors(include_input=False, include_url=False):
                try:
                    found = _locate(parser, detail, code)
                except (AttributeError, IndexError, KeyError, TypeError, ValueError):
                    # Input shaped in a way the mapping did not foresee: the
                    # set is still rejected, without naming a segment.
                    found = None
                if found is None:
                    unplaced.append(detail)
                else:
                    _merge(result, found)
            # A count that disagrees although SE01 matched the segments read
            # (no code 4) means the model is missing segments it was given.
            counted = [d for d in unplaced if "segment count" in d["msg"]]
            stray = [d for d in unplaced if _STRAY.search(d["msg"])]
            if stray or (counted and "4" not in result.set_errors):
                lost = _lost_segments(parser)
                for found in lost:
                    _merge(result, found)
                if not lost:
                    result.set_errors.append("I5")
            # An error about a loop or the whole set has no segment to name.
            # A count error with code 4 is already reported above.
            if any(d not in counted and d not in stray for d in unplaced):
                result.set_errors.append("I5")
            break
        except X12LostSegmentsException:
            # The set closed, but the model holds fewer segments than were
            # read: name each one it lost.
            for found in _lost_segments(parser):
                _merge(result, found)
            break
        except (X12ParseException, ValueError, KeyError, IndexError) as error:
            current = parser._context.loop_name
            loop = _loop_id(getattr(current, "value", current))
            if not _SEGMENT_ID.fullmatch(name):
                # Not a segment identifier, so not something to write in IK301.
                result.set_errors.append("5")
            elif name not in parser._segment_models:
                _merge(result, _SegmentError(name, position, loop, "1"))
            elif isinstance(error, X12ParseException) and position == parser.position:
                # Read, but the transaction has no place for it here.
                _merge(result, _SegmentError(name, position, loop, "2"))
            else:
                found = _SegmentError(name, position, loop, "8")
                names = parser._get_segment_field_names(name)
                if len(fields) > len(names):
                    # More elements than the segment has: the first extra one.
                    found.elements.append((len(names), None, "3"))
                _merge(result, found)
            break

    # A claim whose CLM01 is itself in error is not named by it anywhere.
    rejected_units = {e.business_unit for e in result.segment_errors if e.unit_in_error}
    for error in result.segment_errors:
        if error.business_unit in rejected_units:
            error.business_unit = None

    if result.segment_errors:
        result.set_errors.insert(0, "5")
    result.set_errors = list(dict.fromkeys(result.set_errors))[:5]
    result.accepted = not result.set_errors
    return result


def _merge(result: _SetResult, found: _SegmentError) -> None:
    """One IK3 per segment: element errors in the same segment share it."""
    key = (found.position, found.code)
    existing = result.by_position.get(key)
    if existing is None:
        result.by_position[key] = found
        result.segment_errors.append(found)
        return
    existing.elements += [e for e in found.elements if e not in existing.elements]
    existing.unit_in_error = existing.unit_in_error or found.unit_in_error


def _group_errors(group: _Group) -> List[str]:
    errors = []
    if group.ge is None:
        errors.append("3")
    else:
        if _element(group.ge, 2) != _element(group.gs, 6):
            errors.append("4")
        if _element(group.ge, 1) != str(len(group.sets)):
            errors.append("5")
    if not _NUMBER.fullmatch(_element(group.gs, 6) or ""):
        errors.append("6")
    return errors


def _build_999(
    group: _Group,
    results: List[_SetResult],
    group_errors: List[str],
    control_number: str,
    report_accepted_sets: bool,
) -> X12SegmentGroup:
    from .v5010.segments import SeSegment
    from .v5010.x12_999_005010X231A1.transaction_set import (
        ImplementationAcknowledgment,
    )

    gs_control = _element(group.gs, 6) or ""
    responses = []
    for result in results:
        if result.accepted and not report_accepted_sets:
            continue
        errors = []
        for error in result.segment_errors:
            loop: Dict[str, Any] = {
                "ik3_segment": {
                    "segment_id_code": error.segment_id,
                    "segment_position_in_transaction_set": str(error.position),
                    "loop_identifier_code": error.loop,
                    "implementation_segment_syntax_error_code": error.code,
                }
            }
            if error.business_unit and _copy(error.business_unit[1], 1, 35):
                loop["ctx_segment"] = [
                    {"context_identification": list(error.business_unit)}
                ]
            if error.elements:
                loop["loop_2110"] = [
                    {
                        "ik4_segment": {
                            "position_in_segment": [str(element)]
                            + ([str(component)] if component else []),
                            "implementation_data_element_syntax_error_code": code,
                        }
                    }
                    for element, component, code in error.elements
                ]
            errors.append(loop)
        ik5: Dict[str, Any] = {
            "transaction_set_acknowledgment_code": "A" if result.accepted else "R"
        }
        for index, code in enumerate(result.set_errors, start=1):
            ik5[f"implementation_transaction_set_syntax_error_code_{index}"] = code
        responses.append(
            {
                "ak2_segment": {
                    "transaction_set_identifier_code": result.code,
                    "transaction_set_control_number": result.control_number,
                    "implementation_convention_reference": result.implementation,
                },
                "loop_2100": errors or None,
                "ik5_segment": ik5,
            }
        )

    received = len(results)
    # Data between the sets is in no set, so no IK5 can report it: the whole
    # group is rejected instead of reported as accepted.
    rejected = bool(group_errors) or group.misplaced > 0
    accepted = 0 if rejected else sum(r.accepted for r in results)
    if rejected or accepted == 0:
        verdict = "R"
    elif accepted == received:
        verdict = "A"
    else:
        verdict = "P"
    declared = _element(group.ge, 1) if group.ge else None
    ak9: Dict[str, Any] = {
        "functional_group_acknowledge_code": verdict,
        "number_of_transaction_sets_included": declared
        if declared and re.fullmatch(r"[0-9]{1,6}", declared)
        else str(received),
        "number_of_received_transaction_sets": str(received),
        "number_of_accepted_transaction_sets": str(accepted),
    }
    for index, code in enumerate(group_errors[:5], start=1):
        ak9[f"functional_group_syntax_error_code_{index}"] = code

    structure: Dict[str, Any] = {
        "header": {
            "st_segment": {
                "transaction_set_identifier_code": "999",
                "transaction_set_control_number": control_number,
                "implementation_convention_reference": IMPLEMENTATION_999,
            },
            "ak1_segment": {
                "functional_identifier_code": _copy(_element(group.gs, 1), 2, 2)
                or "ZZ",
                "group_control_number": gs_control
                if re.fullmatch(r"[0-9]{1,9}", gs_control)
                else "0",
                "version_identifier_code": _copy(_element(group.gs, 8), 1, 12),
            },
        },
        "loop_2000": responses or None,
    }
    placeholder = dict(
        structure,
        footer={
            "ak9_segment": ak9,
            "se_segment": {
                "transaction_segment_count": 1,
                "transaction_set_control_number": control_number,
            },
        },
    )
    structure["footer"] = {
        "ak9_segment": ak9,
        "se_segment": SeSegment(
            transaction_segment_count=count_segments(placeholder),
            transaction_set_control_number=control_number,
        ),
    }
    return ImplementationAcknowledgment(**structure)


def _copy(value: Optional[str], shortest: int, longest: int) -> Optional[str]:
    """
    A received value to write back, or None when it cannot be: it is too
    short or too long for the element, or holds a character that is a
    delimiter in the reply (the sender may have used other delimiters).
    """
    if value is None or not shortest <= len(value) <= longest or not _safe(value):
        return None
    return value


def _safe(value: str) -> bool:
    """
    A received value that can be written back: printable ASCII only, and
    none of the reply's delimiters. Control characters, other scripts and
    bidirectional overrides are never copied into a reply.
    """
    return (
        bool(value)
        and all(" " <= c <= "~" for c in value)
        and not any(c in value for c in "~*:^")
    )


def acknowledge_999(
    source: str,
    *,
    allow_paths: bool = True,
    report_accepted_sets: bool = True,
    interchange_control_number: str = "000000001",
    created: Optional[datetime.datetime] = None,
) -> str:
    """
    The 999 implementation acknowledgments for a received interchange: one
    999 transaction set per functional group, in one interchange.

    Each transaction set is read on its own and gets an AK2 loop ending in
    IK5 ``A`` (accepted) or ``R`` (rejected, with the reasons). AK9 gives the
    group's verdict: ``A`` when every set was accepted, ``P`` when some were,
    ``R`` when none were or the group's own envelope is in error (GE missing,
    GS06 and GE02 differ, or GE01 does not count the sets), or when the group
    holds segments outside any transaction set.

    :param source: X12 text, or a path to a file when ``allow_paths``.
    :param allow_paths: Pass ``False`` for input from someone else.
    :param report_accepted_sets: Include an AK2 loop for accepted sets too,
        as Medicare does. With ``False`` only rejected sets get one.
    :param interchange_control_number: ISA13 / IEA02 of the reply.
    :param created: ISA09 / ISA10 and GS04 / GS05 of the reply. Defaults to now.
    :return: The 999 interchange.
    :raises ValueError: if the source is not an X12 interchange or has no
        functional group to acknowledge.
    """
    interchange = _read(source, allow_paths)
    # A group of acknowledgments (GS01 FA, every set a 999 or 997) is not
    # itself acknowledged. A group labelled FA that holds other sets is.
    groups = [
        g
        for g in interchange.groups
        if not (
            (_element(g.gs, 1) or "") == "FA"
            and g.sets
            and all(_element(t.st, 1) in ("999", "997") for t in g.sets)
        )
    ]
    if not groups:
        raise ValueError("no functional group to acknowledge")
    acknowledgments = []
    for index, group in enumerate(groups, start=1):
        group_version = _element(group.gs, 8)
        results = [
            _check_set(s, group_version, interchange.delimiters) for s in group.sets
        ]
        duplicates = _duplicate_controls(group)
        for transaction, result in zip(group.sets, results):
            if _element(transaction.st, 2) in duplicates:
                result.set_errors = list(dict.fromkeys(result.set_errors + ["23"]))[:5]
                result.accepted = False
        acknowledgments.append(
            _build_999(
                group,
                results,
                _group_errors(group),
                str(index).zfill(4),
                report_accepted_sets,
            )
        )
    reply = _answer_envelope(interchange)
    return write_transactions(
        acknowledgments,
        sender_id=reply["sender_id"],
        receiver_id=reply["receiver_id"],
        sender_qualifier=reply["sender_qualifier"],
        receiver_qualifier=reply["receiver_qualifier"],
        interchange_control_number=interchange_control_number,
        created=created,
        usage_indicator=reply["usage_indicator"],
    )


def _duplicate_controls(group: _Group) -> set:
    seen, duplicates = set(), set()
    for transaction in group.sets:
        control = _element(transaction.st, 2)
        (duplicates if control in seen else seen).add(control)
    return duplicates
