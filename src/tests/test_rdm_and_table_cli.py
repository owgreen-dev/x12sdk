"""
Two refusals that must be clean ones.

Pinned here:
- a second RDM where loop 1000B holds one is refused as bad input (a
  ValueError family error, in words, without file content), never an
  AttributeError; in lenient mode it is reported and the next set is read;
- x12sdk-table answers a refusal raised as X12ParseException with its short
  problem list and exit status 2, not a traceback, with and without --lenient.

Every input is generated or invented, and edited inline.
"""

from typing import List

import pytest

from x12sdk import generate
from x12sdk.parsing import X12ParseException
from x12sdk.tables import RowError, main, read_lines
from x12sdk.v4010.segments import RdmSegment as RdmSegment4010
from x12sdk.v5010.segments import RdmSegment as RdmSegment5010
from x12sdk.validation import problems

MARKER = "ZZMARKERZZ"
RDM = f"RDM*EM*{MARKER}*{MARKER}@example.com"
REFUSALS = (ValueError, X12ParseException)


def segments_of(x12: str) -> List[str]:
    return [s.strip() for s in x12.split("~") if s.strip()]


def join(parts: List[str]) -> str:
    return "~\n".join(parts) + "~\n"


def index_of(parts: List[str], prefix: str) -> int:
    return next(i for i, s in enumerate(parts) if s.startswith(prefix))


def with_rdm(copies: int) -> List[str]:
    """An 835 with RDM segments in loop 1000B, SE01 counting them."""
    parts = segments_of(generate.generate_835(seed=1, claims=3))
    first_lx = index_of(parts, "LX*")
    parts[first_lx:first_lx] = [RDM] * copies
    se = index_of(parts, "SE*")
    _, count, control = parts[se].split("*")
    parts[se] = f"SE*{int(count) + copies}*{control}"
    return parts


def followed_by_a_good_set(parts: List[str]) -> str:
    second = segments_of(generate.generate_835(seed=3, claims=2))
    body = second[index_of(second, "ST*") : index_of(second, "SE*") + 1]
    body = [
        s.replace("*0001", "*0002", 1) if s.startswith(("ST*", "SE*")) else s
        for s in body
    ]
    ge = index_of(parts, "GE*")
    control = parts[ge].split("*")[2]
    return join(parts[:ge] + body + [f"GE*2*{control}"] + parts[ge + 1 :])


def assert_no_file_content(error: Exception) -> None:
    assert MARKER not in str(error)
    for problem in problems(error):
        assert MARKER not in problem.location
        assert MARKER not in problem.message


# --- two RDM segments ------------------------------------------------------


@pytest.mark.parametrize("model", [RdmSegment5010, RdmSegment4010])
def test_a_list_of_rdm_records_is_a_validation_error(model):
    record = {
        "report_transmission_code": "EM",
        "name": MARKER,
        "communication_number": f"{MARKER}@example.com",
    }
    with pytest.raises(ValueError) as caught:
        model.model_validate([dict(record), dict(record)])
    assert_no_file_content(caught.value)


def test_one_rdm_is_still_read():
    rows = read_lines(join(with_rdm(1)), allow_paths=False)
    assert rows == read_lines(
        generate.generate_835(seed=1, claims=3), allow_paths=False
    )


def test_two_rdm_segments_are_refused_in_strict_mode():
    with pytest.raises(REFUSALS) as caught:
        read_lines(join(with_rdm(2)), allow_paths=False)
    assert_no_file_content(caught.value)


def test_two_rdm_segments_are_reported_in_lenient_mode():
    errors: List[RowError] = []
    rows = read_lines(
        followed_by_a_good_set(with_rdm(2)),
        allow_paths=False,
        strict=False,
        errors=errors,
    )
    assert rows and {r["transaction_control_number"] for r in rows} == {"0002"}
    assert errors and all(e.transaction == 1 for e in errors)
    assert any("rdm" in f"{e.location} {e.message}".lower() for e in errors)
    for error in errors:
        assert MARKER not in f"{error.claim} {error.location} {error.message}"


# --- x12sdk-table ----------------------------------------------------------


def wrong_ge01() -> str:
    text = generate.generate_835(seed=1, claims=3)
    assert "GE*1*" in text
    return text.replace("GE*1*", "GE*7*", 1)


def unplaceable_segment() -> str:
    parts = segments_of(generate.generate_835(seed=1, claims=3))
    # an 837 line: the loops of an 835 have no place for it
    parts.insert(index_of(parts, "TRN*") + 1, f"SV1*HC:99213*10*UN*1***1*{MARKER}")
    # SE01 is left alone: it matches what the model can hold, so the refusal
    # is the lost-segments one, not the segment count
    return join(parts)


def assert_clean_refusal(code: int, captured, said: str) -> None:
    assert code == 2
    assert captured.out == ""
    assert "could not be read" in captured.err
    assert said in captured.err
    assert "Traceback" not in captured.err
    assert MARKER not in captured.err
    assert len(captured.err.splitlines()) <= 4


@pytest.mark.parametrize("flags", [[], ["--lenient"]], ids=["strict", "lenient"])
def test_cli_wrong_ge01_is_a_problem_list(tmp_path, capsys, flags):
    path = tmp_path / "bad.835"
    path.write_text(wrong_ge01())
    out = tmp_path / "out.csv"
    code = main([str(path), "-o", str(out), *flags])
    assert_clean_refusal(code, capsys.readouterr(), "GE01")
    assert not out.exists()


def test_cli_unplaceable_segment_is_a_problem_list(tmp_path, capsys):
    # strict only: lenient mode reports this set and reads on
    path = tmp_path / "bad.835"
    path.write_text(unplaceable_segment())
    code = main([str(path)])
    assert_clean_refusal(code, capsys.readouterr(), "could not be placed")
