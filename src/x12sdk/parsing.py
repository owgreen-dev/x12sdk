"""
parsing.py

Provides X12 segment parsing support.
"""

import inspect
import logging
import re
from abc import ABC
from collections import defaultdict
from functools import lru_cache, wraps
from importlib import import_module
from importlib.util import find_spec
from typing import Any, Callable, Dict, Iterator, List, Optional, Set, Tuple, get_args

from pydantic import ValidationError
from pydantic_core import InitErrorDetails, PydanticCustomError

from .models import X12Delimiters, X12Segment, X12SegmentGroup, _is_list_field
from .support import get_latest_implementation_version, parse_x12_major_version

logger = logging.getLogger(__name__)

# naming convention for parsing functions:
# parse_nm1_segment, parse_st_segment, etc
PARSING_FUNCTION_REGEX = "set\\_(.)*\\_loop"

# the base transaction prefix used in _load functions
BASE_TRANSACTION_PREFIX = "x12sdk.v"


class X12ParseException(Exception):
    """Raised when an X12 unit of work such as a transaction or segment encounters a parsing error"""

    pass


class X12UnsupportedException(X12ParseException, KeyError):
    """
    Raised when the input names a transaction set, version or segment the
    library does not support. It is also a KeyError, which the readers raised
    for these cases before 3.3.0, so existing ``except KeyError`` code still
    catches it.
    """

    def __str__(self) -> str:
        # KeyError quotes its message; this is a sentence, not a key.
        return Exception.__str__(self)


class X12LostSegmentsException(X12ParseException):
    """
    Raised when a transaction set closes holding fewer segments than were
    read for it: the loops had no place for some of them.
    """

    #: segments the loops had a place for, when known
    _held: Optional[int] = None


# the message of validators.validate_segment_count
_COUNT_ERROR = re.compile(r"SE segment count (\d+) != actual count (\d+)")


def _segment_group(annotation: Any) -> Any:
    """The X12SegmentGroup class inside Optional[...] or List[...]."""
    if isinstance(annotation, type) and issubclass(annotation, X12SegmentGroup):
        return annotation
    for argument in get_args(annotation):
        found = _segment_group(argument)
        if found is not None:
            return found
    return None


def _stray_segments(node: Dict, model: Any, loc: Tuple = ()) -> Iterator[Tuple]:
    """
    Each segment name that a part of the transaction data holds and its model
    has no field for: the location of that part, the name, and how many times.
    """
    for key, value in node.items():
        field = model.model_fields.get(key)
        if key.endswith("_segment"):
            # an empty value is a list a loop initializer prepared, unused
            if field is None and value:
                times = len(value) if isinstance(value, list) else 1
                yield loc, key[: -len("_segment")].upper(), times
            continue
        inner = _segment_group(field.annotation) if field else None
        if inner is None:
            continue
        for i, item in enumerate(value if isinstance(value, list) else [value]):
            if isinstance(item, dict):
                index = (i,) if _is_list_field(field.annotation) else ()
                yield from _stray_segments(item, inner, (*loc, key, *index))


def _field_equals(segment_data: Dict, field_name: str, expected: str) -> bool:
    """
    Case-insensitive equality of a parsed segment field against an expected value.

    A segment that ends before the field, or leaves it empty, has no value for it
    (the key is absent or None), so it is not equal to anything.
    """

    value = segment_data.get(field_name)
    return value is not None and value.upper() == expected.upper()


def match(segment_name: str, conditions: Dict = None) -> Callable:
    """
    The match decorator matches a X12 segment to a decorated function.

    Decorated functions are expected to have the signature: func(context: X12ParserContext).

    The following example matches a NM1 (entity name) segment:

    @match("NM1")
    def the_func(context, segment_data):
       # evaluation occurs here

    The match decorator accepts additional criteria, or conditions, for segment matching. The criteria evaluates a
    matched segment fields using equality checks.

    The following examples matches a NM1 segment where the entity_type_qualifier field is equal to "2",
    or a non-person entity.

    @match("NM1", conditions={"entity_type_qualifier": "2"})
    def the_func(context, segment_data):
       # evaluation occurs here

    Finally, the decorator adds a "segment grouping" attribute to the decorated function to optimize lookups.

    :param segment_name: The X12 segment name
    :param conditions: Dictionary of conditions. Key = x12 segment field name, Value = field value
    """

    conditions = conditions or {}
    segment_group = segment_name.upper()

    def decorator(f):
        # add a segment grouping attribute for the function
        f.segment_group = segment_group

        @wraps(f)
        def wrapped(segment_data: Dict, data_context: X12ParserContext):
            """
            Executes the wrapped function if segment_data matches the segment_name and optional conditions.

            :param segment_data: List of segment fields.
            :param data_context: The X12ParserContext object
            """
            is_matched = segment_group == segment_data["segment_name"].upper()

            if not is_matched:
                return
            elif is_matched and not conditions:
                return f(data_context, segment_data)
            else:
                for k, v in conditions.items():
                    # a field the segment does not carry, or carries empty, matches nothing
                    # evaluate "one of" matches
                    if isinstance(v, list):
                        for i in v:
                            if _field_equals(segment_data, k, i):
                                return f(data_context, segment_data)
                    else:
                        # evaluate single matches
                        if _field_equals(segment_data, k, v):
                            return f(data_context, segment_data)

        return wrapped

    return decorator


class X12ParserContext:
    """
    The X12ParserContext maintains the current parsing position and provides a record cache.

    The parsing position is set using `set_loop_context`, which sets the current loop name and the data structure,
    usually a dictionary, for the loop.

    Cached records include:
    * The current subscriber record
    * The current patient record
    * The current hierarchical segment

    The current hierarchical segment is set in the core parser. Subscriber and patient records are set manually within a
    transaction's loop parser.

    Cached record usage varies based on transaction type.
    """

    @property
    def loop_name(self):
        """return the current loop name"""
        return None if not self.parsed_loops else self.parsed_loops[-1]

    def set_loop_context(self, loop_name: str, loop_container: Dict) -> None:
        """
        Sets the current loop context.

        The loop context includes a list of parsed loops and the loop "container". The "loop container" is expected to
        reference the larger transactional data structure.

        :param loop_name: The "current" loop name.
        :param loop_container: The "current" loop record.
        """

        self.parsed_loops.append(loop_name)
        self.loop_container = loop_container

    def reset_transaction(self) -> None:
        """Resets transactional attributes, including loop attributes."""

        self.parsed_loops.clear()
        self.loop_container.clear()
        self.transaction_data.clear()
        self.transaction_data["header"] = {}
        self.transaction_data["footer"] = {}
        self.is_transaction_complete = False
        self.subscriber_record = None
        self.patient_record = None
        self.hl_segment = None

    def mark_transaction_complete(self) -> None:
        """Marks the current transaction as complete"""

        self.is_transaction_complete = True

    def __init__(self) -> None:
        """
        Configures the X12ParseContext instance.
        The current transaction data record is initialized to include the header and footer keys used in all transaction
        models.
        """

        self.parsed_loops: List[str] = []
        self.loop_container: Optional[Dict] = {}
        self.transaction_data: Optional[Dict] = {"header": {}, "footer": {}}
        self.is_transaction_complete: bool = False
        self.subscriber_record: Optional[Dict] = None
        self.patient_record: Optional[Dict] = None
        self.hl_segment: Optional[Dict] = None


class X12Parser(ABC):
    """
    Parses X12 segments into a transactional model.
    """

    # parsing functions used to create loops in the transaction data model
    loop_parsers = None

    def _lookup_segment_model(self, segment_name) -> X12Segment:
        """
        Searches for a segment model by name.

        :param segment_name: The segment name
        :return: The segment model
        :raises: KeyError if the segment is not found
        """

        try:
            segment_model: Optional[X12Segment] = self._segment_models[segment_name]
        except KeyError:
            # The name comes from the file; log it only when it looks like a
            # segment identifier, so a malformed file cannot write its content
            # (possibly PHI) into the application's logs.
            shown = (
                segment_name
                if re.fullmatch(r"[A-Z][A-Z0-9]{1,2}", str(segment_name))
                else "(not a segment identifier)"
            )
            msg: str = f"Unsupported segment {shown}"
            logger.error(msg)
            raise KeyError(msg) from None
        else:
            return segment_model

    def _get_segment_field_names(self, segment_name) -> List:
        """
        Returns the field names for a specific segment

        :param segment_name: The segment name
        """
        # Only successful model lookups are cached, so unknown names never
        # fill the cache and the cache stays bounded by the segment table.
        field_names = self._field_names_cache.get(segment_name)
        if field_names is not None:
            return field_names

        segment_model: X12Segment = self._lookup_segment_model(segment_name)
        # exclude "meta" fields such as delimiters that are not in the segment data
        field_names = [f for f in segment_model.model_fields if f != "delimiters"]
        self._field_names_cache[segment_name] = field_names
        return field_names

    def _get_multivalue_fields(self, segment_name) -> Dict[str, str]:
        """
        Returns a dictionary of multi-value fields.
        Dictionary key is the field name, the value is the field separator.
        This dictionary is used to split fields appropriately before they are added to the transaction model.

        :param segment_name: The segment name
        :returns: a dictionary containing the multivalue fields and field separator.
            The returned dict is cached on this parser and must be treated as read-only.
        """
        separators = (
            self._delimiters.component_separator,
            self._delimiters.repetition_separator,
        )
        cache_key = (segment_name, separators)
        cached = self._multivalue_cache.get(cache_key)
        if cached is not None:
            return cached

        multivalue_fields: Dict = {}

        segment_model: X12Segment = self._lookup_segment_model(segment_name)

        for field_name, model_data in segment_model.model_fields.items():
            if field_name == "delimiters":
                continue

            if _is_list_field(model_data.annotation):
                is_component_field: bool = (model_data.json_schema_extra or {}).get(
                    "is_component", False
                )
                if is_component_field:
                    multivalue_fields[field_name] = separators[0]
                else:
                    multivalue_fields[field_name] = separators[1]

        self._multivalue_cache[cache_key] = multivalue_fields
        return multivalue_fields

    def _parse_segment(self, segment_name: str, segment_fields: List[str]) -> Dict:
        """
        Parses a X12 segment field list into a data record (dictionary) with field names and values.
        The segment_field values are assigned to field names using the pydantic model for the transaction set.

        :param segment_name: The name of the X12 segment
        :param segment_fields: List of segment field values
        :return: The parsed data as a dictionary.
        """
        specs = self._get_segment_parse_specs(segment_name)

        # segment_fields and field_name lengths may not match
        # drive the mapping with segment_fields as it includes all fields within the transactional context
        # specs includes ALL available fields within the specification
        if len(segment_fields) > len(specs):
            msg = f"Error parsing {segment_name} segment field {len(specs)}"
            raise X12ParseException(msg)

        segment_data: Dict = {}
        for (field_name, multivalue_separator), value in zip(specs, segment_fields):
            if multivalue_separator:
                value = value.split(multivalue_separator)
            segment_data[field_name] = value if value else None

        return segment_data

    def _get_segment_parse_specs(
        self, segment_name: str
    ) -> Tuple[Tuple[str, Optional[str]], ...]:
        """(field_name, separator or None) pairs cached per segment and delimiters.

        Keys are only cached after a segment model is found, so size is bounded
        by the segment model table. The returned tuple is immutable.
        """
        cache_key = (
            segment_name,
            self._delimiters.component_separator,
            self._delimiters.repetition_separator,
        )
        specs = self._parse_specs_cache.get(cache_key)
        if specs is not None:
            return specs

        multivalue_fields = self._get_multivalue_fields(segment_name)
        specs = tuple(
            (field_name, multivalue_fields.get(field_name))
            for field_name in self._get_segment_field_names(segment_name)
        )
        self._parse_specs_cache[cache_key] = specs
        return specs

    def _is_final_segment(self, segment_name) -> bool:
        """Returns True if the segment name is the final segment in a transaction set."""

        return segment_name.lower() == "se"

    def load_model(self) -> X12SegmentGroup:
        """
        Loads the instance's data record into a X12 transactional model.

        :return: The X12 transactional model.
        """

        return self._transaction_model(**self._context.transaction_data)

    def parse(
        self,
        segment_name: str,
        segment_fields: List[str],
        output_delimiters: bool = False,
    ) -> Optional[X12SegmentGroup]:
        """
        Parses an X12 segment into the instance's data record attribute.

        Sets the following context attributes:
        * hl_segment

        Returns a X12 Transaction Model when all segments are received.

        :param segment_name: The name of the X12 segment (ST, HL, NM1, etc)
        :param segment_fields: List of segment field values
        :param output_delimiters: Set to True to include delimiter metadata in the model with each segment.
            Defaults to False
        :return: The X12 Transaction Model if ready, otherwise None.
        """

        model: Optional[X12SegmentGroup] = None

        # every segment of the transaction set is counted, so one the loops
        # could not hold is noticed when the set closes (see below)
        if segment_name == "ST":
            self._received = 0
        self._received += 1

        segment_name_lower = segment_name.lower()

        # convert segment data to a dictionary "record"
        segment_data: Dict = self._parse_segment(segment_name, segment_fields)
        if output_delimiters:
            # All delimiter dump values are immutable strings; hand each segment
            # its own shallow copy so callers cannot mutate shared cache state.
            if (
                self._delimiters_dump is None
                or self._delimiters is not self._delimiters_dump_src
            ):
                self._delimiters_dump_src = self._delimiters
                self._delimiters_dump = self._delimiters.model_dump()
            segment_data["delimiters"] = self._delimiters_dump.copy()

        if segment_name_lower == "hl":
            self._context.hl_segment = segment_data

        for loop_parser in self._loop_parsers[segment_name]:
            try:
                loop_parser(segment_data, self._context)
            except (LookupError, TypeError, AttributeError) as e:
                # A loop parser assumes the segments before this one built the
                # loops it writes into. When the input breaks that assumption the
                # parser fails with a bare KeyError, TypeError or AttributeError
                # that names no segment. The cause is not asserted here: a defect
                # in the parser on valid input would land here too.
                # The message must not carry file content (it may be PHI): the
                # HL number appears only when it is a plain number, and the
                # original error, whose text can quote a value, is kept as
                # __cause__ and named by type only.
                hl_segment = self._context.hl_segment or {}
                hl_id = hl_segment.get("hierarchical_id_number")
                hl_text = (
                    hl_id
                    if isinstance(hl_id, str) and re.fullmatch(r"[0-9]{1,12}", hl_id)
                    else "not a plain number"
                    if hl_id
                    else None
                )
                msg = (
                    f"Could not place {segment_name} segment in the transaction; "
                    f"the input is probably malformed. "
                    f"Current loop: {self._context.loop_name}, "
                    f"current HL: {hl_text}. "
                    f"Original error: {type(e).__name__} (see __cause__)"
                )
                # The cause keeps its type and traceback, but not its message,
                # which can quote the file (LookupError: "Service Provider ID
                # <HL02> not found") and would reach any logged traceback.
                withheld = "(message withheld: it may quote file content)"
                try:
                    cause = type(e)(withheld)
                except Exception:  # an exception type that takes other arguments
                    cause = LookupError(f"{type(e).__name__}: {withheld}")
                cause.__traceback__ = e.__traceback__
                raise X12ParseException(msg) from cause

        segment_key = f"{segment_name_lower}_segment"

        # write segment data
        # check for existing list entries for repeating segments
        existing_value = self._context.loop_container.get(segment_key)
        if existing_value is None:
            self._context.loop_container[segment_key] = segment_data
        elif isinstance(existing_value, list):
            self._context.loop_container[segment_key].append(segment_data)
        else:
            # A repeated segment whose loop initializer did not pre-seed a
            # list. Never drop it silently: promote the entry to a list so
            # the model either accepts the repeat or reports it clearly.
            self._context.loop_container[segment_key] = [
                existing_value,
                segment_data,
            ]

        # close transaction set and return the model
        if self._is_final_segment(segment_name):
            self._context.mark_transaction_complete()
            # checked before the reset, so a refused set's records and count stay
            # for callers that report where the loss was
            try:
                model: X12SegmentGroup = self.load_model()
                self._refuse_lost_segments(model, self._received)
            except (ValidationError, X12LostSegmentsException) as error:
                named = self._name_stray_segments(error)
                if named is None:
                    raise
                raise named from None
            self._received = 0
            self._context.reset_transaction()
            return model

    def __init__(
        self,
        transaction_model: X12SegmentGroup,
        loop_parsers: Dict,
        segment_models: Dict,
        x12_delimiters: Optional[X12Delimiters] = None,
    ) -> None:
        """
        Configures the parser instance

        :param transaction_model: The X12 transaction model.
        :param loop_parsers: The parser functions used to identify loop boundaries in the X12 transaction.
        :param segment_models: Dictionary mapping segment names to domain models
        :param x12_delimiters: The delimiters used to parse segments and fields.
        """
        self._transaction_model: X12SegmentGroup = transaction_model
        self._loop_parsers: Dict = loop_parsers
        self._segment_models: Dict = segment_models
        self._delimiters: X12Delimiters = x12_delimiters or X12Delimiters()
        self._context: X12ParserContext = X12ParserContext()
        self._received: int = 0
        # Per-instance metadata caches; keys are only added after a segment
        # model is found, so they all stay bounded by the segment model table.
        self._field_names_cache: Dict[str, List[str]] = {}
        self._multivalue_cache: Dict[Tuple[str, Tuple[str, str]], Dict[str, str]] = {}
        self._parse_specs_cache: Dict[
            Tuple[str, Tuple[str, str]], Tuple[Tuple[str, Optional[str]], ...]
        ] = {}
        self._delimiters_dump: Optional[Dict[str, str]] = None
        self._delimiters_dump_src: Optional[X12Delimiters] = None

    def _name_stray_segments(self, error: Exception) -> Optional[Exception]:
        """
        The error for a refused set that has segments in loops with no field
        for them: it names each one, beside the other problems found. None when
        there is no such segment, or the transaction does not ask for this.

        The type stays the one that was raised, because callers catch it: an
        X12LostSegmentsException when SE01 matches the segments the model kept
        and nothing else is wrong, a ValidationError otherwise.
        """
        model = self._transaction_model
        if not model._names_stray_segments:
            return None
        data = self._context.transaction_data
        strays = list(_stray_segments(data, model))
        if not strays:
            return None

        found = []
        held = None  # segments in the model, when it got as far as counting
        if isinstance(error, X12LostSegmentsException):
            held = error._held
        else:
            for problem in error.errors(include_url=False):
                count = _COUNT_ERROR.search(problem["msg"])
                if not count:
                    found.append(problem)
                    continue
                # The model counts without the strays, and that error keeps the
                # checks after it from running: run them with the count it has.
                stated, held = int(count[1]), int(count[2])
                if stated != self._received:
                    message = (
                        f"Value error, SE segment count {stated} != actual count "
                        f"{self._received}"
                    )
                    found.append(dict(problem, msg=message))
                se = dict(
                    data["footer"]["se_segment"], transaction_segment_count=str(held)
                )
                try:
                    model(**dict(data, footer=dict(data["footer"], se_segment=se)))
                except ValidationError as hidden:
                    found += hidden.errors(include_url=False)

        problems = []
        for loc, name, _ in strays:
            part = next((p for p in reversed(loc) if isinstance(p, str)), "")
            if part.startswith("loop_"):
                place = f"inside loop {part[len('loop_') :].upper()}"
            else:
                place = f"in the {part or 'transaction set'}"
            message = f"Value error, {name} {place} is not allowed"
            problems.append(("value_error", loc, message))
        if held is not None:
            # a loop that opened twice, say, is lost without a stray segment
            other = self._received - held - sum(times for _, _, times in strays)
            if other > 0:
                message = (
                    f"Value error, {other} other segment{'s' if other != 1 else ''} "
                    f"could not be placed in the loops"
                )
                problems.append(("value_error", (), message))
        if isinstance(error, X12LostSegmentsException):
            # each text once: the same segment can be misplaced in many claims
            texts = dict.fromkeys(m[len("Value error, ") :] for _, _, m in problems)
            named = X12LostSegmentsException(f"{error} {'; '.join(texts)}.")
            named._held = held
            return named
        problems += [(p["type"], p["loc"], p["msg"]) for p in found]
        return ValidationError.from_exception_data(
            model.__name__,
            [
                InitErrorDetails(
                    type=PydanticCustomError(kind, message), loc=loc, input=None
                )
                for kind, loc, message in problems
            ],
            hide_input=True,
        )

    @staticmethod
    def _refuse_lost_segments(model: X12SegmentGroup, received: int) -> None:
        """
        Refuses a transaction set whose model holds fewer segments than were
        read for it.

        A segment the loops have no place for (a patient name after a missing
        HL segment, say) or a loop that opens twice would otherwise be dropped
        while the set still validated, and the claims that followed could be
        attributed to the wrong patient. The model's own SE01 check has
        already made SE01 equal to the number of segments it holds, so the
        two counts are compared here. The message carries no file content.
        """
        placed = model.footer.se_segment.transaction_segment_count
        if received != placed:
            lost = received - placed
            lost_segments = X12LostSegmentsException(
                f"{lost} segment{'s' if lost != 1 else ''} of the transaction "
                f"set could not be placed in its loops, so the set would lose data: "
                f"{received} segments were read but the model holds {placed}. "
                f"The file is malformed, for example an HL segment is missing "
                f"or segments are out of order."
            )
            lost_segments._held = placed
            raise lost_segments


def _transaction_module(
    transaction_code: str, implementation_version: str, part: str
) -> str:
    """
    The name of a transaction set's ``parsing`` or ``transaction_set`` module.

    Both values come from the file (ST01 and GS08 or ST03), so neither may
    choose what is imported: the version must be one the library lists and
    the code three digits, and the module must exist.
    """
    latest_implementation_version = get_latest_implementation_version(
        implementation_version
    )
    if not isinstance(transaction_code, str) or not re.fullmatch(
        r"[0-9]{3}", transaction_code
    ):
        raise KeyError("ST01 is not a transaction set identifier code")
    major_version = parse_x12_major_version(implementation_version)
    name = (
        f"{BASE_TRANSACTION_PREFIX}{major_version}"
        f".x12_{transaction_code}_{latest_implementation_version}"
    )
    try:
        found = find_spec(name) is not None
    except ModuleNotFoundError:
        found = False
    if not found:
        raise KeyError(
            f"Transaction set {transaction_code} "
            f"({latest_implementation_version}) is not supported"
        )
    return f"{name}.{part}"


@lru_cache
def _load_loop_parsers(transaction_code: str, implementation_version) -> Dict:
    """Returns dictionary of Loop Parsers indexed by segment name"""
    pattern = re.compile(PARSING_FUNCTION_REGEX)
    loop_parsers = defaultdict(list)

    parsing_module = import_module(
        _transaction_module(transaction_code, implementation_version, "parsing")
    )

    funcs = [
        value
        for name, value in inspect.getmembers(parsing_module, inspect.isfunction)
        if pattern.match(name)
    ]

    for f in funcs:
        loop_parsers[f.segment_group].append(f)

    return loop_parsers


@lru_cache
def _load_transaction_model(
    transaction_code: str, implementation_version: str
) -> X12SegmentGroup:
    """Returns the transaction model for the x12 transaction"""

    transaction_module = import_module(
        _transaction_module(transaction_code, implementation_version, "transaction_set")
    )

    # return transaction set model
    for _, class_value in inspect.getmembers(transaction_module, inspect.isclass):
        if hasattr(class_value, "schema"):
            props: Set = set(class_value.model_json_schema()["properties"])
            # transaction set models have header and footer attributes
            if props.issuperset({"header", "footer"}):
                return class_value


@lru_cache
def _load_segment_lookup(implementation_version: str) -> Dict:
    """
    Returns a segment lookup dictionary for a specific implementation version.
    The lookup dictionary is implemented as Key = segment name, Value = segment model.
    The implementation version is the version identifier used in the ST03 - 005010X279A1, 005010X212, etc.

    :param implementation_version: The X12 implementation version used in ST03
    """
    major_version = parse_x12_major_version(implementation_version)
    module_name = f"{BASE_TRANSACTION_PREFIX}{major_version}.segments"
    segment_module = import_module(module_name)
    segment_lookup = [
        v for k, v in inspect.getmembers(segment_module) if k == "SEGMENT_LOOKUP"
    ][0]
    return segment_lookup


def create_parser(
    transaction_code: str, implementation_version: str, x12_delimiters: X12Delimiters
) -> X12Parser:
    """
    Creates a versioned X12 transaction parser.

    The parser includes "loop parsers" which initialize data structures for new loops as needed.

    :param transaction_code: The X12 transaction code (270, 271, 834, etc).
    :param implementation_version: The X12 implementation version (005010X279A1).
    :param x12_delimiters: The delimiters used to parse segments and fields.
    :raises: ModuleNotFoundError if the transaction module does not exist.
    :raises: ValueError if the transaction module exists, but a parser class cannot be found.
    """

    transaction_model: X12SegmentGroup = _load_transaction_model(
        transaction_code, implementation_version
    )
    loop_parsers: Dict = _load_loop_parsers(transaction_code, implementation_version)
    segment_lookup: Dict = _load_segment_lookup(implementation_version)
    return X12Parser(transaction_model, loop_parsers, segment_lookup, x12_delimiters)
