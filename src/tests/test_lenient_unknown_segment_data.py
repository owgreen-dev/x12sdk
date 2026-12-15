"""
A set refused for an unknown segment keeps the records that were read.

Pinned here:
- the TransactionFailure carries data and model_class, as it does for lost
  segments; the error stays "Unsupported segment XYZ";
- the next set is still read;
- an unsupported set or version still has data None, and strict mode still
  raises;
- the tables yield no rows for such a set and report it.

Every input is generated, edited inline.
"""

from typing import Any, List

import pytest

from x12sdk import generate
from x12sdk.io import TransactionFailure, X12ModelReader
from x12sdk.parsing import X12UnsupportedException
from x12sdk.tables import RowError, read_lines

GENERATORS = {
    "271": lambda seed: generate.generate_271(seed=seed, members=2),
    "277": lambda seed: generate.generate_277(seed=seed, patients=2),
    "835": lambda seed: generate.generate_835(seed=seed, claims=3),
}
CODES = sorted(GENERATORS)
#: where the unknown segment goes, as an offset from ST within the set
PLACES = ["early", "middle", "before_se"]


def segments_of(x12: str) -> List[str]:
    return [s.strip() for s in x12.split("~") if s.strip()]


def join(parts: List[str]) -> str:
    return "~\n".join(parts) + "~\n"


def index_of(parts: List[str], prefix: str) -> int:
    return next(i for i, s in enumerate(parts) if s.startswith(prefix))


def set_of(parts: List[str]) -> List[str]:
    return parts[index_of(parts, "ST*") : index_of(parts, "SE*") + 1]


def with_unknown(code: str, place: str):
    """The file's segments with XYZ*1 added and counted, and how many came first."""
    parts = segments_of(GENERATORS[code](1))
    st, se = index_of(parts, "ST*"), index_of(parts, "SE*")
    at = {"early": st + 2, "middle": (st + se) // 2, "before_se": se}[place]
    _, count, control = parts[se].split("*")
    parts[se] = f"SE*{int(count) + 1}*{control}"
    parts.insert(at, "XYZ*1")
    return parts, at - st


def followed_by_a_good_set(code: str, parts: List[str]) -> List[str]:
    body = [
        s.replace("*0001", "*0002", 1) if s.startswith(("ST*", "SE*")) else s
        for s in set_of(segments_of(GENERATORS[code](3)))
    ]
    ge = index_of(parts, "GE*")
    control = parts[ge].split("*")[2]
    return parts[:ge] + body + [f"GE*2*{control}"] + parts[ge + 1 :]


def read_lenient(parts: List[str]) -> List[Any]:
    with X12ModelReader(join(parts), allow_paths=False) as reader:
        return list(reader.lenient_models())


def model_class_of(code: str) -> type:
    with X12ModelReader(GENERATORS[code](1), allow_paths=False) as reader:
        return type(next(iter(reader.models())))


def record_names(node: Any) -> List[str]:
    if isinstance(node, dict):
        own = [node["segment_name"]] if "segment_name" in node else []
        return own + [n for v in node.values() for n in record_names(v)]
    if isinstance(node, list):
        return [n for v in node for n in record_names(v)]
    return []


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("code", CODES)
def test_the_failure_holds_the_records_read(code, place):
    parts, before = with_unknown(code, place)
    (failure,) = read_lenient(parts)
    assert isinstance(failure, TransactionFailure)
    assert isinstance(failure.error, X12UnsupportedException)
    assert failure.error.args[0] == "Unsupported segment XYZ"
    assert failure.control_number == "0001"
    assert failure.data is not None
    assert failure.model_class is model_class_of(code)
    st = failure.data["header"]["st_segment"]
    assert st["transaction_set_identifier_code"] == code
    held = record_names(failure.data)
    assert "XYZ" not in held
    # every segment ahead of the unknown one; reading further is not required
    ahead = [s.split("*")[0] for s in set_of(parts)[:before]]
    for name in set(ahead):
        assert held.count(name) >= ahead.count(name), name


@pytest.mark.parametrize("place", ["early", "middle"])
@pytest.mark.parametrize("code", CODES)
def test_the_next_set_is_still_read(code, place):
    parts, _ = with_unknown(code, place)
    items = read_lenient(followed_by_a_good_set(code, parts))
    assert len(items) == 2
    assert isinstance(items[0], TransactionFailure)
    assert items[0].index == 1 and items[0].data is not None
    assert isinstance(items[1], model_class_of(code))
    assert items[1].header.st_segment.transaction_set_control_number == "0002"


@pytest.mark.parametrize("code", CODES)
def test_an_unsupported_set_has_no_data(code):
    parts = segments_of(GENERATORS[code](1))
    st = index_of(parts, "ST*")
    parts[st] = parts[st].replace(f"ST*{code}*", "ST*850*", 1)
    (failure,) = read_lenient(parts)
    assert isinstance(failure.error, X12UnsupportedException)
    assert failure.data is None


@pytest.mark.parametrize("code", CODES)
def test_an_unsupported_version_has_no_data(code):
    parts = segments_of(GENERATORS[code](1))
    gs = index_of(parts, "GS*")
    version = parts[gs].split("*")[8]
    parts = [s.replace(version, "009999X999") for s in parts]
    (failure,) = read_lenient(parts)
    assert isinstance(failure.error, X12UnsupportedException)
    assert failure.data is None


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("code", CODES)
def test_strict_mode_still_raises(code, place):
    parts, _ = with_unknown(code, place)
    with pytest.raises(X12UnsupportedException, match="Unsupported segment XYZ"):
        with X12ModelReader(join(parts), allow_paths=False) as reader:
            list(reader.models())


@pytest.mark.parametrize("place", PLACES)
def test_the_tables_take_no_rows_from_such_a_set(place):
    parts, _ = with_unknown("835", place)
    errors: List[RowError] = []
    rows = read_lines(
        join(followed_by_a_good_set("835", parts)),
        allow_paths=False,
        strict=False,
        errors=errors,
    )
    assert rows and {r["transaction_control_number"] for r in rows} == {"0002"}
    assert errors and all(e.transaction == 1 for e in errors)
    assert any("Unsupported segment XYZ" in e.message for e in errors)


@pytest.mark.parametrize("unknown", ["before_rdm", "after_rdm"])
def test_an_unknown_segment_beside_a_repeated_rdm(unknown):
    parts = segments_of(GENERATORS["835"](1))
    rdm = ["RDM*EM*A*a@example.com"] * 2
    added = ["XYZ*1", *rdm] if unknown == "before_rdm" else [*rdm, "XYZ*1"]
    at = index_of(parts, "LX*")
    _, count, control = parts[index_of(parts, "SE*")].split("*")
    parts[index_of(parts, "SE*")] = f"SE*{int(count) + len(added)}*{control}"
    parts[at:at] = added
    items = read_lenient(followed_by_a_good_set("835", parts))
    assert len(items) == 2
    assert isinstance(items[0], TransactionFailure)
    assert items[0].error.args[0] == "Unsupported segment XYZ"
    # the records may or may not be kept; the two fields must agree
    if items[0].data is None:
        assert items[0].model_class is None
    else:
        assert isinstance(items[0].data, dict)
        assert items[0].model_class is model_class_of("835")
    assert isinstance(items[1], model_class_of("835"))
    assert items[1].header.st_segment.transaction_set_control_number == "0002"
