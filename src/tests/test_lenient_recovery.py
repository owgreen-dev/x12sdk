"""
Lenient 835 recovery hides nothing.

Pinned here:
- the checks that run only on the whole set (SE01, unique LX numbers) are
  still reported when a bad claim sends the set through recovery;
- when an LX loop cannot be kept, every claim under it is reported by its
  CLP01; no claim disappears without a RowError, and other LX loops are kept.

Every input is generated, edited inline.
"""

from typing import List

import pytest

from x12sdk import generate
from x12sdk.tables import RowError, read_lines

ADDED = [
    "CLP*PCNDENIED*4*100*0**CH*111",
    "CAS*CO*45*100",
    "NM1*QC*1*DOE*JANE****MI*X1",
]
ALL = {"PCN000001", "PCN000002", "PCN000003"}


def segments_of(x12: str) -> List[str]:
    return [s.strip() for s in x12.split("~") if s.strip()]


def join(parts: List[str]) -> str:
    return "~\n".join(parts) + "~\n"


def clean_parts() -> List[str]:
    return segments_of(generate.generate_835(seed=1, claims=3))


def claim_positions(parts: List[str]) -> List[int]:
    return [i for i, s in enumerate(parts) if s.startswith("CLP*")]


def recount(parts: List[str]) -> List[str]:
    """SE01 set to the number of segments from ST to SE."""
    st = next(i for i, s in enumerate(parts) if s.startswith("ST*"))
    se = next(i for i, s in enumerate(parts) if s.startswith("SE*"))
    out = list(parts)
    out[se] = f"SE*{se - st + 1}*{parts[se].split('*')[2]}"
    return out


def unbalance(parts: List[str], claim: int) -> List[str]:
    out = list(parts)
    i = claim_positions(out)[claim]
    fields = out[i].split("*")
    fields[4] = str(round(float(fields[4]) + 1, 2))
    out[i] = "*".join(fields)
    return out


def truncated() -> List[str]:
    """SE01 counts a denied claim whose three segments are then taken out."""
    parts = clean_parts()
    plb = next(i for i, s in enumerate(parts) if s.startswith("PLB*"))
    parts = recount(parts[:plb] + ADDED + parts[plb:])
    return [s for s in parts if s not in ADDED]


def lenient(parts: List[str]):
    errors: List[RowError] = []
    rows = read_lines(join(parts), allow_paths=False, strict=False, errors=errors)
    return rows, errors


def numbers(rows) -> set:
    return {row["patient_control_number"] for row in rows}


def reported(errors: List[RowError]) -> set:
    return {e.claim for e in errors if e.claim}


def count_errors(errors: List[RowError]) -> List[RowError]:
    return [e for e in errors if "segment count" in e.message]


def test_the_generated_file_is_as_these_tests_assume():
    parts = clean_parts()
    assert [s for s in parts if s.startswith("LX*")] == ["LX*1"]
    assert [parts[i].split("*")[1] for i in claim_positions(parts)] == sorted(ALL)
    assert recount(parts) == parts


def test_a_clean_file_is_unchanged():
    rows, errors = lenient(clean_parts())
    assert rows == read_lines(join(clean_parts()), allow_paths=False)
    assert numbers(rows) == ALL
    assert errors == []


# --- checks on the whole set -----------------------------------------------


def test_a_wrong_se01_alone_is_reported():
    with pytest.raises(ValueError, match="segment count"):
        read_lines(join(truncated()), allow_paths=False)
    _, errors = lenient(truncated())
    assert len(count_errors(errors)) == 1


def test_a_wrong_se01_is_still_reported_beside_a_bad_claim():
    _, errors = lenient(unbalance(truncated(), 1))
    assert "PCN000002" in reported(errors)
    assert len(count_errors(errors)) == 1, [e.message for e in errors]


def test_a_bad_claim_with_a_right_se01_reports_no_segment_count():
    rows, errors = lenient(unbalance(clean_parts(), 1))
    assert numbers(rows) == ALL - {"PCN000002"}
    assert reported(errors) == {"PCN000002"}
    assert count_errors(errors) == []


def test_repeated_lx_numbers_are_still_reported_beside_a_bad_claim():
    parts = clean_parts()
    third = claim_positions(parts)[2]
    parts = recount(parts[:third] + ["LX*1"] + parts[third:])
    with pytest.raises(ValueError, match="duplicate assigned_numbers"):
        read_lines(join(parts), allow_paths=False)
    _, errors = lenient(unbalance(parts, 1))
    assert "PCN000002" in reported(errors)
    assert any("duplicate assigned_numbers" in e.message for e in errors), [
        e.message for e in errors
    ]


# --- an LX loop that cannot be kept ----------------------------------------


def with_lx_before(parts: List[str], claim: int, lx: str) -> List[str]:
    i = claim_positions(parts)[claim]
    return recount(parts[:i] + [lx] + parts[i:])


def with_cas_after_lx1(parts: List[str]) -> List[str]:
    i = parts.index("LX*1") + 1
    return recount(parts[:i] + ["CAS*CO*45*100"] + parts[i:])


def assert_left_out(parts: List[str], lost: set) -> None:
    rows, errors = lenient(parts)
    assert numbers(rows) == ALL - lost
    assert reported(errors) == lost, [(e.claim, e.location) for e in errors]


def test_a_bad_lx_reports_each_claim_under_it():
    parts = with_lx_before(clean_parts(), 1, "LX*X")
    assert_left_out(parts, {"PCN000002", "PCN000003"})
    assert count_errors(lenient(parts)[1]) == []  # SE01 is right


def test_a_bad_lx_leaves_the_loops_around_it():
    parts = with_lx_before(clean_parts(), 1, "LX*X")
    parts = with_lx_before(parts, 2, "LX*3")
    assert_left_out(parts, {"PCN000002"})
    assert count_errors(lenient(parts)[1]) == []  # SE01 is right


def test_a_stray_cas_under_lx_reports_each_claim_under_it():
    assert_left_out(with_cas_after_lx1(clean_parts()), ALL)


def test_a_stray_cas_under_lx_keeps_the_other_loop():
    parts = with_cas_after_lx1(with_lx_before(clean_parts(), 2, "LX*2"))
    assert_left_out(parts, {"PCN000001", "PCN000002"})


# --- SE01 spellings --------------------------------------------------------


def with_se01(parts: List[str], stated: str) -> List[str]:
    return [f"SE*{stated}*0001" if s.startswith("SE*") else s for s in parts]


def test_an_se01_that_is_no_number_is_reported_not_raised():
    _, errors = lenient(with_se01(unbalance(clean_parts(), 1), "²"))
    assert any("se_segment" in e.location for e in errors), [
        (e.location, e.message) for e in errors
    ]


@pytest.mark.parametrize("stated", ["+999", "999.0", " 999", "999_0"])
def test_a_wrong_se01_is_reported_however_it_is_spelled(stated):
    parts = with_se01(unbalance(clean_parts(), 1), stated)
    _, errors = lenient(parts)
    assert "PCN000002" in reported(errors)
    assert len(count_errors(errors)) == 1, [e.message for e in errors]


# --- a second payer or payee block -----------------------------------------

ADDRESS = ["N3*1 A ST", "N4*SPRINGFIELD*IL*59965"]
SECOND_BLOCKS = {
    # the block added, the prefix it goes before, the length of the block it replaces
    "payer": (["N1*PR*OTHER PAYER", *ADDRESS], "N1*PE*", 3),
    "payee": (["N1*PE*OTHER CLINIC*XX*1914177765", *ADDRESS], "LX*", 1),
}


def with_second_block(which: str, bad_claim: bool, count: str) -> List[str]:
    """
    ``count`` is "file" for an SE01 counting every segment, or "kept" for one
    counting only what remains once the first block has been replaced.
    """
    block, before, replaced = SECOND_BLOCKS[which]
    parts = clean_parts()
    i = next(i for i, s in enumerate(parts) if s.startswith(before))
    parts = recount(parts[:i] + block + parts[i:])
    if count == "kept":
        se = next(s for s in parts if s.startswith("SE*"))
        parts = with_se01(parts, str(int(se.split("*")[1]) - replaced))
    return unbalance(parts, 1) if bad_claim else parts


def assert_nothing_returned(parts: List[str]) -> List[RowError]:
    rows, errors = lenient(parts)
    assert rows == [], sorted({(r["payer_name"], r["payee_name"]) for r in rows})
    assert any("could not be placed" in e.message for e in errors), [
        (e.location, e.message) for e in errors
    ]
    return errors


@pytest.mark.parametrize("bad_claim", [False, True], ids=["balanced", "bad_claim"])
@pytest.mark.parametrize("which", ["payer", "payee"])
def test_a_second_block_returns_no_rows(which, bad_claim):
    errors = assert_nothing_returned(with_second_block(which, bad_claim, "file"))
    assert count_errors(errors) == [], "SE01 is right"


@pytest.mark.parametrize("bad_claim", [False, True], ids=["balanced", "bad_claim"])
@pytest.mark.parametrize("which", ["payer", "payee"])
def test_a_second_block_with_se01_at_the_kept_count(which, bad_claim):
    assert_nothing_returned(with_second_block(which, bad_claim, "kept"))


def with_second_block_in_a_claim(which: str, claim: int) -> List[str]:
    """The second block before the first SVC of a claim, SE01 counting it."""
    parts = clean_parts()
    start = claim_positions(parts)[claim]
    i = next(i for i in range(start, len(parts)) if parts[i].startswith("SVC*"))
    return recount(parts[:i] + SECOND_BLOCKS[which][0] + parts[i:])


@pytest.mark.parametrize("where", ["before_claims", "in_claim_2", "in_claim_3"])
@pytest.mark.parametrize("which", ["payer", "payee"])
def test_a_second_block_reports_every_claim_read(which, where):
    if where == "before_claims":
        parts = with_second_block(which, False, "file")
    else:
        parts = with_second_block_in_a_claim(which, int(where[-1]) - 1)
    errors = assert_nothing_returned(parts)
    assert reported(errors) == ALL, [(e.claim, e.location, e.message) for e in errors]


# --- two faults in the LX loops --------------------------------------------


def test_a_duplicate_lx_that_is_also_left_out_is_still_reported():
    parts = clean_parts()
    third = claim_positions(parts)[2]
    parts = recount(parts[:third] + ["LX*1", "CAS*CO*45*1"] + parts[third:])
    _, errors = lenient(parts)
    assert any("duplicate assigned_numbers" in e.message for e in errors), [
        (e.claim, e.location, e.message) for e in errors
    ]
