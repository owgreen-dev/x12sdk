"""
test_parse_metadata_caching.py

Regression tests for per-segment metadata and delimiter-dump caching,
loop list-field name caching, chunked segment-reader buffer completion,
and optimized date/decimal/count/duplicate-code parse helpers.
"""

import pytest

from x12sdk.config import IsaDelimiters
from x12sdk.io import X12SegmentReader
from x12sdk.models import X12Delimiters, _is_list_field, _list_field_names
from x12sdk.parsing import _segment_group, create_parser

_ISA_TEMPLATE = (
    "ISA*03*9876543210*01*9876543210*30*000000005      *30*12345          "
    "*131031*1147*^*00501*000000907*1*T*:~"
)


def _isa_for(terminator: str) -> str:
    assert len(_ISA_TEMPLATE) == IsaDelimiters.SEGMENT_LENGTH
    assert _ISA_TEMPLATE[IsaDelimiters.SEGMENT_TERMINATOR] == "~"
    return _ISA_TEMPLATE[: IsaDelimiters.SEGMENT_TERMINATOR] + terminator


def _segment_input(parser, segment_name, **values):
    names = parser._get_segment_field_names(segment_name)
    fields = ["0"] * (max(names.index(k) for k in values) + 1)
    fields[0] = segment_name
    for k, v in values.items():
        fields[names.index(k)] = v
    return fields


def test_multivalue_metadata_cache_respects_parser_delimiters():
    default_delims = X12Delimiters()
    custom_delims = X12Delimiters(
        element_separator="|",
        repetition_separator=";",
        segment_terminator="?",
        component_separator="!",
    )
    p_default = create_parser("837", "005010X222A2", default_delims)
    p_custom = create_parser("837", "005010X222A2", custom_delims)

    # EB has both repetition (service_type_code) and component
    # (procedure_identifier) list fields.
    d_def = p_default._parse_segment(
        "EB",
        _segment_input(
            p_default, "EB", service_type_code="1^2", procedure_identifier="A:B"
        ),
    )
    d_cus = p_custom._parse_segment(
        "EB",
        _segment_input(
            p_custom, "EB", service_type_code="1;2", procedure_identifier="A!B"
        ),
    )
    assert d_def["service_type_code"] == ["1", "2"]
    assert d_def["procedure_identifier"] == ["A", "B"]
    assert d_cus["service_type_code"] == ["1", "2"]
    assert d_cus["procedure_identifier"] == ["A", "B"]

    # Changing delimiters on the same parser instance must not serve stale
    # separator splits from the cache.
    p_default._delimiters = custom_delims
    d_switched = p_default._parse_segment(
        "EB",
        _segment_input(
            p_default, "EB", service_type_code="3;4", procedure_identifier="C!D"
        ),
    )
    assert d_switched["service_type_code"] == ["3", "4"]
    assert d_switched["procedure_identifier"] == ["C", "D"]

    # Switching back gives the original results again.
    p_default._delimiters = default_delims
    assert (
        p_default._parse_segment(
            "EB",
            _segment_input(
                p_default, "EB", service_type_code="1^2", procedure_identifier="A:B"
            ),
        )
        == d_def
    )


def test_parsed_segment_dicts_and_split_lists_are_independent():
    parser = create_parser("837", "005010X222A2", X12Delimiters())
    r1 = parser._parse_segment(
        "NM1", _segment_input(parser, "NM1", name_last_or_organization_name="DOE")
    )
    r2 = parser._parse_segment(
        "NM1", _segment_input(parser, "NM1", name_last_or_organization_name="SMITH")
    )
    assert r1 is not r2
    r1["name_last_or_organization_name"] = "MUTATED"
    assert r2["name_last_or_organization_name"] == "SMITH"

    a = parser._parse_segment(
        "EB", _segment_input(parser, "EB", service_type_code="1^2")
    )
    b = parser._parse_segment(
        "EB", _segment_input(parser, "EB", service_type_code="1^2")
    )
    assert a["service_type_code"] == b["service_type_code"] == ["1", "2"]
    assert a["service_type_code"] is not b["service_type_code"]


def test_unknown_segment_names_are_not_cached():
    parser = create_parser("837", "005010X222A2", X12Delimiters())
    with pytest.raises(KeyError):
        parser._get_segment_field_names("ZZZZ")
    with pytest.raises(KeyError):
        parser._get_multivalue_fields("ZZZZ")
    assert "ZZZZ" not in parser._field_names_cache
    assert not any(k[0] == "ZZZZ" for k in parser._multivalue_cache)


def test_list_field_names_and_wrapping_scoped_per_model_class():
    parser = create_parser("837", "005010X222A2", X12Delimiters())
    tm = parser._transaction_model
    group_classes = []
    for field in tm.model_fields.values():
        g = _segment_group(field.annotation)
        if g is not None and g not in group_classes:
            group_classes.append(g)
        if len(group_classes) == 3:
            break
    assert len(group_classes) >= 2

    for cls in group_classes:
        expected_list_fields = tuple(
            name for name, f in cls.model_fields.items() if _is_list_field(f.annotation)
        )
        assert _list_field_names(cls) == expected_list_fields

        # A bare dict for a list field is wrapped; non-list fields untouched.
        sample = {name: {"marker": i} for i, name in enumerate(expected_list_fields)}
        non_list = [
            name for name in cls.model_fields if name not in expected_list_fields
        ][:3]
        for name in non_list:
            sample[name] = {"leave": "me"}
        wrapped = cls._wrap_single_repeatable_segments(sample)
        for name in expected_list_fields:
            assert isinstance(wrapped[name], list) and len(wrapped[name]) == 1
        for name in non_list:
            assert isinstance(wrapped[name], dict) and "leave" in wrapped[name]


@pytest.mark.parametrize("buffer_size", [1, 2, 3, 7, 16, 64, 512, 1_000_000])
@pytest.mark.parametrize("terminator", ["~", "\n", "\r"])
def test_segment_reader_across_buffer_boundaries(buffer_size, terminator):
    layout = "".join(c for c in ("\r", "\n") if c != terminator)
    long_note = "注記é" * 400  # multibyte UTF-8, longer than any small buffer
    between = terminator + layout if layout else terminator
    body = between.join(
        [
            "NTE*1*" + long_note,
            "NM1*IL*1*García*José",
            "",
            "DTP*291*D8*20261231",
        ]
    )
    text = _isa_for(terminator) + body  # no trailing terminator at EOF

    results = []
    for size in (1_000_000, buffer_size):
        with X12SegmentReader(text, allow_paths=False) as reader:
            reader._buffer_size = size
            results.append(list(reader.segments()))
    assert results[0] == results[1]

    names = [name for name, _ in results[1]]
    assert names[-3:] == ["NTE", "NM1", "DTP"]
    nte_fields = [f for name, f in results[1] if name == "NTE"][0]
    assert nte_fields == ["NTE", "1", long_note]


@pytest.mark.parametrize("size", [1, 2, 5, 6, 7, 13, 14, 15, 16, 105, 106, 107, 200])
def test_segment_reader_terminator_at_exact_buffer_end(size):
    text = _isa_for("~") + "ST*837*0001~" + ("NM1*IL*1*DOE*J~" * 20) + "SE*22*0001~"
    results = []
    for s in (1_000_000, size):
        with X12SegmentReader(text, allow_paths=False) as reader:
            reader._buffer_size = s
            results.append(list(reader.segments()))
    assert results[0] == results[1]


def test_undecodable_byte_after_the_buffer_does_not_hide_earlier_models(tmp_path):
    """A bad byte past the read buffer is met only after the models before it.

    A segment that crosses the buffer boundary used to make the reader decode
    a whole further buffer before yielding anything, so a file with a byte
    that cannot be decoded later on failed before the sets already read were
    returned (main returns them, then raises).
    """
    from x12sdk.generate import generate_837p
    from x12sdk.io import X12ModelReader

    data = bytearray((generate_837p(seed=7, claims=20) * 333).encode())
    data[1_500_000] = 0xFF
    path = tmp_path / "undecodable.x12"
    path.write_bytes(bytes(data))

    models = 0
    with pytest.raises(UnicodeDecodeError):
        with X12ModelReader(str(path)) as reader:
            for _ in reader.models():
                models += 1
    assert models > 0


def test_output_delimiters_cache_gives_independent_dicts_per_segment():
    from x12sdk.generate import generate_837p
    from x12sdk.io import X12ModelReader

    text = generate_837p(seed=11, claims=3)
    with X12ModelReader(text, allow_paths=False, output_delimiters=True) as r:
        models = list(r.models())
    assert len(models) == 1

    # Also exercise X12Parser.parse directly so raw segment dicts are inspectable
    with X12SegmentReader(text, allow_paths=False) as reader:
        segs = [(n, f) for n, f in reader.segments() if n != "SE"][:12]
    parser = create_parser("837", "005010X222A2", X12Delimiters())
    for name, fields in segs:
        parser.parse(name, fields, True)

    found = []

    def collect(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k.endswith("_segment") and isinstance(v, dict) and "delimiters" in v:
                    found.append(v["delimiters"])
                collect(v)
        elif isinstance(node, list):
            for item in node:
                collect(item)

    collect(parser._context.transaction_data)
    assert len(found) >= 2
    first = found[0]
    for other in found[1:]:
        assert other == first
        assert other is not first

    # Mutating one segment's delimiters dict must not poison later segments
    saved = dict(first)
    first["element_separator"] = "CORRUPTED"
    parser.parse("HL", ["HL", "99", "1", "22", "1"], True)
    parser._parse_segment("ST", [])
    fresh = parser._delimiters_dump.copy()
    assert fresh == saved


def test_count_segments_agrees_on_root_live_dicts_and_dumped_models():
    from x12sdk.generate import generate_835, generate_837p
    from x12sdk.io import X12ModelReader
    from x12sdk.support import count_segments

    for text in (generate_835(seed=5, claims=8), generate_837p(seed=5, claims=8)):
        with X12ModelReader(text, allow_paths=False) as r:
            m = list(r.models())[0]
        assert count_segments(m.__dict__) == count_segments(m.model_dump())

    # Plain dict trees with dict and list segment records count each segment once
    data = {
        "header": {
            "st_segment": {"a": 1},
            "ref_segment": [{"a": 1}, {"a": 2}],
            "cur_segment": None,
        },
        "loop_a": [
            {"nm1_segment": {"a": 1}},
            {"nm1_segment": {"a": 2}, "ref_segment": [{"a": 1}]},
        ],
    }
    # header: 1 dict + 2 list + 0 None = 3; loop_a: 1 + (1 + 1) = 3; total = 6
    assert count_segments(data) == 6


def test_parse_x12_date_fast_paths_match_documented_contract():
    import datetime

    from x12sdk.support import parse_x12_date

    assert parse_x12_date("20120501") == datetime.date(2012, 5, 1)
    assert parse_x12_date("20240229") == datetime.date(2024, 2, 29)
    assert type(parse_x12_date("20120501")) is datetime.date
    dt = parse_x12_date("201205011010")
    assert dt == datetime.datetime(2012, 5, 1, 10, 10) and type(dt) is datetime.datetime
    d = datetime.date(2026, 1, 1)
    assert parse_x12_date(d) is d
    dt_in = datetime.datetime(2026, 1, 1, 12, 0)
    assert parse_x12_date(dt_in) is dt_in
    assert parse_x12_date("") is None and parse_x12_date(None) is None

    for bad in ("2026-01-01", "２０２６０１０１", "2026010123", "202601012", 20260101):
        with pytest.raises(ValueError) as exc:
            parse_x12_date(bad)
        assert (
            str(exc.value)
            == "invalid date: expected CCYYMMDD or CCYYMMDDHHMM in ASCII digits"
        )

    for bad in ("20260229", "00000101", "202601012400", "202601012360", "20261301"):
        with pytest.raises(ValueError) as exc:
            parse_x12_date(bad)
        assert str(exc.value) == "invalid date: not a calendar date or time"
        assert exc.value.__suppress_context__ is True


def test_check_x12_decimal_digit_limits_without_per_char_sum():
    from decimal import Decimal

    from x12sdk.models import _check_x12_decimal

    # 18 digits in various shapes all pass
    for good in (
        "9" * 18,
        "-" + "9" * 18,
        "." + "9" * 18,
        "9" * 17 + ".",
        "-9" * 1 + "9" * 16,
        " 12.30 ",
    ):
        _check_x12_decimal("amt", good)
    _check_x12_decimal("amt", "")
    _check_x12_decimal("amt", None)
    _check_x12_decimal("amt", Decimal("123.45"))

    for bad in ("9" * 19, "." + "9" * 19, "-" + "9" * 19, "9" * 10 + "." + "9" * 10):
        with pytest.raises(ValueError) as exc:
            _check_x12_decimal("amt", bad)
        assert str(exc.value) == "amt has more than 18 digits"

    for nonnum in ("+5", "1_000", "1e5", "١٢", "NaN"):
        with pytest.raises(ValueError) as exc:
            _check_x12_decimal("amt", nonnum)
        assert str(exc.value) == "amt must be a plain decimal number"


def test_duplicate_code_helper_handles_models_dicts_and_short_lists():
    from types import SimpleNamespace

    from x12sdk.validators import validate_duplicate_date_qualifiers

    # None / 0 / 1 items never report duplicates
    for val in (None, [], [{"date_time_qualifier": "037"}]):
        ns = SimpleNamespace(dtp_segment=val)
        assert validate_duplicate_date_qualifiers(ns) is ns

    # Two real forms handled by the validator: dicts and BaseModel instances
    from pydantic import BaseModel

    class _Seg(BaseModel):
        date_time_qualifier: str

    for seg in ({"date_time_qualifier": "037"}, _Seg(date_time_qualifier="037")):
        ns = SimpleNamespace(dtp_segment=[seg, seg])
        with pytest.raises(ValueError) as exc:
            validate_duplicate_date_qualifiers(ns)
        assert (
            str(exc.value) == "Duplicate dtp_segment.date_time_qualifier codes {'037'}"
        )
