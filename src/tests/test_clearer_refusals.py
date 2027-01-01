"""
test_clearer_refusals.py

A refused file says what is wrong with it. Pinned here:
- in the 837s, a segment in a loop that has no place for it is named with the
  loop, instead of only reporting a wrong SE segment count or a loss;
- a segment that may appear once in its loop and is repeated is reported in
  words, at its own location, in every transaction set;
- lenient 835 reading names every claim it leaves out, also when the part that
  is invalid is outside the claims, and lists a claim's own errors beside
  those of its LX loop.

What is accepted and what is refused does not change: the guards say so.

Inputs are the synthetic samples and generated files, edited inline.
"""

import glob
import os
import re
from typing import List, Tuple

import pytest
from pydantic import ValidationError

from x12sdk import generate
from x12sdk.acknowledge import acknowledge_999
from x12sdk.io import TransactionFailure, X12ModelReader
from x12sdk.parsing import X12LostSegmentsException
from x12sdk.tables import RowError, read_lines
from x12sdk.v4010.segments import BprSegment as Bpr4010
from x12sdk.validation import check

from .eligibility.test_repeats_eligibility import EB, build, entity
from .support import resources_directory


def segments_of(x12: str) -> List[str]:
    return [s.strip() for s in x12.split("~") if s.strip()]


def join(parts: List[str]) -> str:
    return "~\n".join(parts) + "~\n"


def sample(name: str) -> List[str]:
    with open(os.path.join(resources_directory, name)) as handle:
        return segments_of(handle.read())


def index_of(parts: List[str], prefix: str) -> int:
    return next(i for i, s in enumerate(parts) if s.startswith(prefix))


def recount(parts: List[str]) -> List[str]:
    """SE01 set to the number of segments from ST to SE."""
    st, se = index_of(parts, "ST*"), index_of(parts, "SE*")
    out = list(parts)
    out[se] = f"SE*{se - st + 1}*{parts[se].split('*')[2]}"
    return out


def size(parts: List[str]) -> int:
    """The segments from ST to SE."""
    return index_of(parts, "SE*") - index_of(parts, "ST*") + 1


def insert_after(parts: List[str], anchor: str, *added: str) -> List[str]:
    """The segments added after the first one that starts with ``anchor``."""
    i = index_of(parts, anchor) + 1
    return parts[:i] + list(added) + parts[i:]


def with_count(parts: List[str], count: str) -> List[str]:
    """``right``: SE01 counts every segment. ``stale``: it is left as it was."""
    return recount(parts) if count == "right" else parts


def problems_of(parts: List[str]):
    result = check(join(parts), allow_paths=False)
    assert result.valid is False
    assert result.transactions == []
    return result.problems


def reported(parts: List[str]) -> List[Tuple[str, str]]:
    return [(p.location, p.message) for p in problems_of(parts)]


def read(parts: List[str]) -> list:
    with X12ModelReader(join(parts), allow_paths=False) as reader:
        return list(reader.models())


def refusal(parts: List[str]) -> List[str]:
    """The messages of the ValidationError the reader raises, and no other."""
    with pytest.raises(ValidationError) as caught:
        read(parts)
    found = [e["msg"].replace("Value error, ", "") for e in caught.value.errors()]
    assert sorted(found) == sorted(m for _, m in reported(parts))
    return found


def loss(parts: List[str]) -> List[str]:
    """What the X12LostSegmentsException the reader raises names, in order.

    SE01 is the number of segments the model kept: the message has it and the
    number read. check() gives the same message once, for the whole file.
    """
    with pytest.raises(X12LostSegmentsException) as caught:
        read(parts)
    message = str(caught.value)
    kept = int(float(parts[index_of(parts, "SE*")].split("*")[1]))
    counts = f"{size(parts)} segments were read but the model holds {kept}."
    assert counts in message
    assert reported(parts) == [("", message)]
    head, names = message.split("segments are out of order. ")
    assert "not allowed" not in head and names.endswith(".")
    return names[:-1].split("; ")


def refusal_or_loss(parts: List[str], error: type) -> List[str]:
    """What is named by the one error type that is expected."""
    return {ValidationError: refusal, X12LostSegmentsException: loss}[error](parts)


def set_errors(parts: List[str]) -> List[str]:
    """The IK3, IK4 and IK5 segments of the 999 for a file, in order."""
    reply = segments_of(acknowledge_999(join(parts), allow_paths=False))
    return [s for s in reply if s.startswith(("IK3*", "IK4*", "IK5*"))]


def assert_not_quoted(text: str, segment: str) -> None:
    for value in segment.split("*")[1:]:
        assert len(value) < 4 or value not in text, value


# --- the unedited files ----------------------------------------------------

SAMPLES = sorted(
    os.path.relpath(path, resources_directory)
    for path in glob.glob(os.path.join(resources_directory, "*_00*", "*.*"))
)


def test_samples_of_every_transaction_set_are_present():
    assert {name.split("_")[0] for name in SAMPLES} >= {
        "270",
        "271",
        "276",
        "277",
        "834",
        "835",
        "837",
        "999",
    }


@pytest.mark.parametrize("name", SAMPLES)
def test_every_sample_stays_valid(name):
    result = check(join(sample(name)), allow_paths=False)
    assert result.valid is True, [p.message for p in result.problems]


# --- a segment in a loop that has no place for it --------------------------

PRO = "837_005010X222A2/demo.cob.example3.C.837"
INST = "837_005010X223A3/institutional-claim-note-and-form.837i"
DENTAL = "837_005010X224A2/tertiary-two-line-adjudications.837"
INST_4010 = "837_004010X096A1/institutional.837"
PRO_4010 = "837_004010X098A1/dependent-commercial-insurance-cob-two-patients.837"

# the sample, the segment it goes after, the segment added, the loop it is in
STRAYS = {
    "5010_professional_claim": (PRO, "HI*", "PRV*PE*PXC*203BF0100Y", "2300"),
    "5010_professional_line": (PRO, "DTP*472*", "PER*IC*JANE*TE*5555550100", "2400"),
    "5010_professional_provider": (PRO, "PRV*PE*", "DMG*D8*19700101*F", "2310B"),
    "5010_professional_other": (PRO, "OI*", "NTE*ADD*INVENTED NOTE", "2320"),
    "5010_institutional_claim": (INST, "CL1*", "PRV*AT*PXC*203BF0100Y", "2300"),
    "5010_institutional_line": (INST, "DTP*472*", "PER*IC*JANE*TE*5555550100", "2400"),
    "5010_institutional_provider": (INST, "NM1*71*", "DMG*D8*19700101*F", "2310A"),
    "5010_institutional_other": (INST, "OI*", "NTE*ADD*INVENTED NOTE", "2320"),
    "5010_dental_claim": (DENTAL, "DTP*472*", "DMG*D8*19700101*F", "2300"),
    "5010_dental_line": (DENTAL, "TOO*", "PER*IC*JANE*TE*5555550100", "2400"),
    "5010_dental_provider": (DENTAL, "PRV*PE*", "DTP*472*D8*20251201", "2310B"),
    "5010_dental_other": (DENTAL, "OI*", "TOO*JP*8", "2320"),
    "4010_institutional_claim": (
        INST_4010,
        "CL1*",
        "PER*IC*JANE*TE*5555550100",
        "2300",
    ),
    "4010_institutional_line": (INST_4010, "DTP*472*", "DMG*D8*19700101*F", "2400"),
    "4010_institutional_provider": (INST_4010, "PRV*AT*", "N3*1 INVENTED ST", "2310A"),
    "4010_institutional_other": (INST_4010, "OI*", "HI*BK:4779", "2320"),
    "4010_professional_claim": (PRO_4010, "CR2*", "PER*IC*JANE*TE*5555550100", "2300"),
    "4010_professional_line": (PRO_4010, "DTP*472*", "DMG*D8*19700101*F", "2400"),
    "4010_professional_provider": (PRO_4010, "PRV*PE*", "N3*1 INVENTED ST", "2310B"),
    "4010_professional_other": (PRO_4010, "SBR*S*", "HI*BK:4779", "2320"),
}
# SE01 counts the misplaced segment, or only the segments the model kept
COUNTS = {"right": ValidationError, "stale": X12LostSegmentsException}
stray_cases = pytest.mark.parametrize("case", STRAYS.values(), ids=STRAYS.keys())
both_counts = pytest.mark.parametrize("count", COUNTS)


def stray(case: Tuple[str, str, str, str], count: str) -> List[str]:
    name, anchor, segment, _ = case
    return with_count(insert_after(sample(name), anchor, segment), count)


def not_allowed(case: Tuple[str, str, str, str]) -> str:
    return f"{case[2].split('*')[0]} inside loop {case[3]} is not allowed"


# A guard: these files were refused before too.
@both_counts
@stray_cases
def test_a_segment_in_the_wrong_loop_is_refused(case, count):
    problems_of(stray(case, count))
    with pytest.raises(COUNTS[count]):
        read(stray(case, count))


@both_counts
@stray_cases
def test_a_segment_in_the_wrong_loop_is_named_with_the_loop(case, count):
    found = refusal_or_loss(stray(case, count), COUNTS[count])
    assert found.count(not_allowed(case)) == 1, found


@both_counts
@stray_cases
def test_the_reader_names_the_segment_and_the_loop(case, count):
    with pytest.raises(COUNTS[count]) as caught:
        read(stray(case, count))
    assert not_allowed(case) in str(caught.value)
    assert_not_quoted(str(caught.value), case[2])


@stray_cases
def test_a_right_count_is_not_reported_as_wrong(case):
    found = [p.message for p in problems_of(stray(case, "right"))]
    assert not any("SE segment count" in m for m in found), found


# The 999 names the segment and its position, and a clearer message from the
# model must not cost it that.
@both_counts
@stray_cases
def test_the_999_names_the_segment_and_its_position(case, count):
    parts = stray(case, count)
    position = index_of(parts, case[1]) + 1 - index_of(parts, "ST*") + 1
    assert set_errors(parts) == [
        f"IK3*{case[2].split('*')[0]}*{position}**2",
        "IK5*R*5" if count == "right" else "IK5*R*5*4",
    ]


def test_a_segment_twice_in_the_wrong_loop_is_named_once():
    name, anchor, segment, _ = case = STRAYS["5010_professional_line"]
    parts = recount(insert_after(sample(name), anchor, segment, segment))
    found = [p.message for p in problems_of(parts)]
    assert found == [not_allowed(case)]


GUIDES = {
    "5010_professional": PRO,
    "5010_institutional": INST,
    "5010_dental": DENTAL,
    "4010_institutional": INST_4010,
    "4010_professional": PRO_4010,
}
every_837 = pytest.mark.parametrize("name", GUIDES.values(), ids=GUIDES.keys())
TRN = "TRN*1*INVENTED1"


# TRN has no place in an 837: in the header, in any loop, or before the SE
@every_837
def test_no_loop_of_an_837_reports_only_the_count(name):
    parts = sample(name)
    unnamed = []
    for i in range(index_of(parts, "ST*"), index_of(parts, "SE*")):
        edited = recount(parts[: i + 1] + [TRN] + parts[i + 1 :])
        found = [p.message for p in problems_of(edited)]
        place = r"in the header" if i < index_of(parts, "NM1*41*") else None
        place = place or r"inside loop [0-9]{4}[A-Z]*"
        if not (
            len(found) == 1 and re.fullmatch(f"TRN {place} is not allowed", *found)
        ):
            unnamed.append((parts[i].split("*")[0], found))
    assert unnamed == []


@both_counts
@every_837
def test_a_segment_with_no_place_in_the_header_is_named(name, count):
    parts = with_count(insert_after(sample(name), "BHT*", TRN), count)
    found = refusal_or_loss(parts, COUNTS[count])
    assert found == ["TRN in the header is not allowed"]
    assert set_errors(parts)[0] == "IK3*TRN*3**2"


# --- a misplaced segment beside other problems -----------------------------


def edit_all(parts: List[str], pattern: str, element: int, value: str) -> List[str]:
    """One element changed in every segment that matches."""
    out = []
    for segment in parts:
        if re.match(pattern, segment):
            fields = segment.split("*")
            fields[element] = value
            segment = "*".join(fields)
        out.append(segment)
    assert out != parts
    return out


def edit_first(parts: List[str], prefix: str, element: int, value: str) -> List[str]:
    i = index_of(parts, prefix)
    return parts[:i] + edit_all([parts[i]], "", element, value) + parts[i + 1 :]


MARKER = "ZZMARKERZZ"


def bad_claim(parts: List[str]) -> List[str]:
    return edit_first(parts, "CLM*", 2, MARKER)


def bad_line(parts: List[str]) -> List[str]:
    line = next(s for s in parts if re.match(r"SV[123]\*", s))
    return edit_first(parts, line, 3 if line.startswith("SV2") else 2, MARKER)


def bad_lines(parts: List[str]) -> List[str]:
    element = 3 if any(s.startswith("SV2*") for s in parts) else 2
    return edit_all(parts, r"SV[123]\*", element, MARKER)


def blank_claim_total(parts: List[str]) -> List[str]:
    return edit_first(parts, "CLM*", 2, "")


def blank_line_charges(parts: List[str]) -> List[str]:
    element = 3 if any(s.startswith("SV2*") for s in parts) else 2
    return edit_all(parts, r"SV[123]\*", element, "")


def bad_line_number(parts: List[str]) -> List[str]:
    return edit_first(parts, "LX*", 1, MARKER)


def bad_other_subscriber(parts: List[str]) -> List[str]:
    """The entity type of the name in loop 2330A, below loop 2320."""
    other = [i for i, s in enumerate(parts) if s.startswith("SBR*")][1]
    return parts[:other] + edit_first(parts[other:], "NM1*IL*", 2, MARKER)


def missing_claim_name(parts: List[str]) -> List[str]:
    """No N4 after the billing provider's N3: a required segment is absent."""
    i = index_of(parts, "N4*")
    return parts[:i] + parts[i + 1 :]


# what is wrong besides, and after which segments a TRN is added, in which loops
BESIDE = {
    "same_loop": (bad_claim, {"CLM*": "2300"}),
    "same_loop_pattern": (bad_line_number, {"LX*": "2400"}),
    "same_loop_blank": (blank_claim_total, {"CLM*": "2300"}),
    "child_loop_blank": (blank_line_charges, {"CLM*": "2300"}),
    "many_blank_far_below": (blank_line_charges, {"HL*1*": "2000A"}),
    "two_nested_blank": (blank_line_charges, {"HL*1*": "2000A", "CLM*": "2300"}),
    "child_loop": (bad_line, {"CLM*": "2300"}),
    "grandchild_loop": (bad_other_subscriber, {"CLM*": "2300"}),
    "required_segment_below": (missing_claim_name, {"HL*1*": "2000A"}),
    "many_lines_far_below": (bad_lines, {"HL*1*": "2000A"}),
    "loop_above": (bad_claim, {"LX*": "2400"}),
    "unrelated_loop": (bad_line, {"NM1*85*": "2010AA"}),
    "two_nested": (bad_lines, {"HL*1*": "2000A", "CLM*": "2300"}),
    "two_apart": (bad_claim, {"NM1*85*": "2010AA", "LX*": "2400"}),
    "header_and_line": (bad_lines, {"BHT*": "", "LX*": "2400"}),
}
beside = pytest.mark.parametrize("case", BESIDE.values(), ids=BESIDE.keys())


def with_strays(parts: List[str], strays: dict) -> List[str]:
    for anchor in strays:
        parts = insert_after(parts, anchor, TRN)
    return recount(parts)


def moved(errors: List[str], parts: List[str], edited: List[str]) -> List[str]:
    """IK3 and IK4 with each position as it is once the TRNs are in."""
    st = index_of(edited, "ST*")
    kept = [i - st + 1 for i, s in enumerate(edited) if i >= st and s != TRN]
    out = []
    for error in errors:
        fields = error.split("*")
        if fields[0] == "IK3":
            fields[2] = str(kept[int(fields[2]) - 1])
        out.append("*".join(fields))
    return out


@every_837
@beside
def test_a_misplaced_segment_hides_no_other_problem(name, case):
    damage, strays = case
    parts = recount(damage(sample(name)))
    before = reported(parts)
    after = reported(with_strays(parts, strays))
    added = [
        f"TRN inside loop {loop} is not allowed"
        if loop
        else "TRN in the header is not allowed"
        for loop in strays.values()
    ]
    assert before
    assert [p for p in after if p[1] not in added] == before
    assert sorted(m for _, m in after if m in added) == sorted(added)


@every_837
@beside
def test_the_999_keeps_the_other_errors_beside_a_misplaced_segment(name, case):
    damage, strays = case
    parts = recount(damage(sample(name)))
    edited = with_strays(parts, strays)
    *before, set_before = set_errors(parts)
    *after, set_after = set_errors(edited)
    st = index_of(edited, "ST*")
    added = [
        f"IK3*TRN*{i - st + 1}**2" for i, segment in enumerate(edited) if segment == TRN
    ]
    assert len(added) == len(strays)
    assert [s for s in after if s not in added] == moved(before, parts, edited)
    assert [s for s in after if s in added] == added
    # the set's own codes stay, with 5 for the segment errors
    codes = set(set_before.split("*")[2:]) | {"5"}
    assert set_after.split("*")[:2] == ["IK5", "R"]
    assert sorted(set_after.split("*")[2:]) == sorted(codes)


@every_837
@pytest.mark.parametrize(
    "anchor, loop",
    [("CLM*", "2300"), ("LX*", "2400"), ("NM1*85*", "2010AA")],
    ids=["claim", "line", "billing_provider"],
)
def test_a_wrong_claim_total_is_reported_beside_a_misplaced_segment(name, anchor, loop):
    parts = edit_first(sample(name), "CLM*", 2, "7.77")
    before = reported(parts)
    assert any("CLM02" in message for _, message in before)
    after = reported(with_strays(parts, {anchor: loop}))
    assert [p for p in after if "TRN inside" not in p[1]] == before


@every_837
def test_a_wrong_hl_parent_is_reported_beside_a_misplaced_segment(name):
    parts = edit_first(sample(name), "HL*2*", 2, "7")
    before = reported(parts)
    after = reported(with_strays(parts, {"LX*": "2400"}))
    assert [p for p in after if "TRN inside" not in p[1]] == before


@every_837
@beside
def test_no_message_quotes_the_file(name, case):
    damage, strays = case
    stray_value = f"{MARKER}2"
    parts = [
        s.replace("INVENTED1", stray_value)
        for s in with_strays(damage(sample(name)), strays)
    ]
    assert any(stray_value in s for s in parts)
    for location, message in reported(parts):
        assert MARKER not in f"{location} {message}"
    with pytest.raises(ValidationError) as caught:
        read(parts)
    error = caught.value
    while error is not None:  # a logged traceback shows the whole chain
        assert MARKER not in str(error)
        assert MARKER not in repr(error)
        error = error.__cause__ or error.__context__


# --- a misplaced segment and what SE01 says --------------------------------


def with_se01(parts: List[str], value: object) -> List[str]:
    i = index_of(parts, "SE*")
    fields = parts[i].split("*")
    fields[1] = str(value)
    return parts[:i] + ["*".join(fields)] + parts[i + 1 :]


def ik3_of(parts: List[str], segment: str) -> List[str]:
    """The IK3 a 999 needs for each place the segment is in the file."""
    st, name = index_of(parts, "ST*"), segment.split("*")[0]
    return [f"IK3*{name}*{i - st + 1}**2" for i, s in enumerate(parts) if s == segment]


IN_CLAIM = "TRN inside loop 2300 is not allowed"
# SE01 for a file of n segments, one of them misplaced
SE01 = {
    "all": lambda n: f"{n}",
    "all_decimal": lambda n: f"{n}.0",
    "all_space": lambda n: f" {n}",
    "without": lambda n: f"{n - 1}",
    "without_decimal": lambda n: f"{n - 1}.0",
    "without_space": lambda n: f" {n - 1}",
}
every_se01 = pytest.mark.parametrize("se01", SE01.values(), ids=SE01.keys())
every_se01_and_error = pytest.mark.parametrize(
    "se01, error",
    [
        (se01, COUNTS["stale" if key.startswith("without") else "right"])
        for key, se01 in SE01.items()
    ],
    ids=SE01.keys(),
)


@every_837
@every_se01_and_error
def test_a_misplaced_segment_is_named_however_se01_counts_it(name, se01, error):
    parts = with_strays(sample(name), {"CLM*": "2300"})
    parts = with_se01(parts, se01(size(parts)))
    assert refusal_or_loss(parts, error) == [IN_CLAIM]
    named = [s for s in set_errors(parts) if s.startswith("IK3*")]
    assert named == ik3_of(parts, TRN)


@every_837
@every_se01_and_error
def test_lenient_reading_gives_a_failure_however_se01_counts(name, se01, error):
    parts = with_strays(sample(name), {"CLM*": "2300"})
    parts = with_se01(parts, se01(size(parts)))
    with X12ModelReader(join(parts), allow_paths=False) as reader:
        (failure,) = reader.lenient_models()
    assert isinstance(failure, TransactionFailure)
    assert type(failure.error) is error
    assert IN_CLAIM in str(failure.error)
    with pytest.raises(error) as caught:
        read(parts)
    assert str(failure.error) == str(caught.value)


@every_837
def test_a_loss_names_the_same_segment_and_loop_once(name):
    """Three in the first claim and one in a second claim, all of one text."""
    parts = sample(name)
    start = index_of(parts, "CLM*")
    end = next(
        i for i in range(start, len(parts)) if parts[i].startswith(("HL*", "SE*"))
    )
    parts = recount(parts[:end] + parts[start:end] + parts[end:])
    kept = size(parts)
    parts = insert_after(parts, "CLM*", TRN, TRN, TRN)
    second = [i for i, s in enumerate(parts) if s.startswith("CLM*")][1]
    parts = parts[: second + 1] + [TRN] + parts[second + 1 :]
    assert loss(with_se01(parts, kept)) == [IN_CLAIM]


@every_837
def test_a_loss_names_the_header_and_each_loop(name):
    strays = {"BHT*": "", "CLM*": "2300", "LX*": "2400"}
    parts = with_strays(sample(name), strays)
    assert sorted(loss(with_se01(parts, size(parts) - 3))) == [
        "TRN in the header is not allowed",
        IN_CLAIM,
        "TRN inside loop 2400 is not allowed",
    ]


@every_837
@beside
def test_another_problem_makes_it_a_validation_error_at_any_count(name, case):
    damage, strays = case
    parts = with_strays(damage(sample(name)), strays)
    stale = with_se01(parts, size(parts) - len(strays))
    found = refusal(stale)
    named = [m for m in found if m.startswith("TRN in")]
    assert len(named) == len(strays)
    assert len(found) > len(named)


@every_837
@pytest.mark.parametrize("value", ["99", "99.0"])
def test_a_wrong_count_is_reported_once_against_the_segments_in_the_file(name, value):
    parts = with_strays(sample(name), {"CLM*": "2300"})
    n = size(parts)
    assert n != 99
    parts = with_se01(parts, value)
    assert sorted(refusal(parts)) == [
        f"SE segment count 99 != actual count {n}",
        IN_CLAIM,
    ]
    assert set_errors(parts) == [*ik3_of(parts, TRN), "IK5*R*5*4"]


@every_837
@pytest.mark.parametrize("value", ["X", MARKER, "", "0"])
def test_an_unusable_count_is_reported_beside_a_misplaced_segment(name, value):
    plain = reported(with_se01(sample(name), value))
    assert [location for location, _ in plain] == [
        "footer.se_segment.transaction_segment_count"
    ]
    parts = with_se01(with_strays(sample(name), {"CLM*": "2300"}), value)
    after = reported(parts)
    assert [p for p in after if p[1] != IN_CLAIM] == plain
    assert len(after) == 2
    for message in refusal(parts):
        # a 0 is also in the loop's name and in the limit
        assert value in ("", "0") or value not in message
        assert "input_value" not in message
    assert ik3_of(parts, TRN)[0] in set_errors(parts)


# Segments lost another way: a second patient name loop replaces the first.
PATIENTS = {
    "5010_professional": PRO,
    "5010_institutional": "837_005010X223A3/generated-dependent-patients.837",
    "5010_dental": "837_005010X224A2/dependent-orthodontic.837",
    "4010_institutional": "837_004010X096A1/automobile-accident-home-health.837",
    "4010_professional": PRO_4010,
}


def patient_name(parts: List[str]) -> Tuple[int, int]:
    """Where the first patient name loop starts and ends."""
    start = end = index_of(parts, "NM1*QC*")
    while parts[end].startswith(("NM1*QC*", "N3*", "N4*", "DMG*", "REF*", "PER*")):
        end += 1
    return start, end


def two_patient_names(name: str) -> Tuple[List[str], str, int]:
    """TRN is misplaced; the first patient name loop is lost."""
    parts = sample(name)
    start, end = patient_name(parts)
    parts = parts[:end] + parts[start:]
    return with_strays(parts, {"CLM*": "2300"}), IN_CLAIM, end - start


def no_patient_level(name: str) -> Tuple[List[str], str, int]:
    """Without the patient's HL, PAT is misplaced and the name loop is lost."""
    parts = sample(name)
    start, end = patient_name(parts)
    assert parts[start - 2].startswith("HL*") and parts[start - 1].startswith("PAT*")
    payer = "2010BC" if "004010" in name else "2010BB"
    return (
        recount(parts[: start - 2] + parts[start - 1 :]),
        f"PAT inside loop {payer} is not allowed",
        end - start,
    )


LOST = {f"{k}_name_twice": (two_patient_names, v) for k, v in PATIENTS.items()}
# in the professional guides a PAT may follow the subscriber
LOST.update(
    {
        f"{k}_no_level": (no_patient_level, PATIENTS[k])
        for k in PATIENTS
        if "professional" not in k
    }
)
OTHERS = "other segments could not be placed in the loops"


@pytest.mark.parametrize("case", LOST.values(), ids=LOST.keys())
@pytest.mark.parametrize("suffix", ["", ".0"], ids=["whole", "decimal"])
@pytest.mark.parametrize("count", ["read", "placed"])
def test_segments_lost_another_way_are_counted_beside_a_misplaced_one(
    case, count, suffix
):
    build_file, name = case
    parts, misplaced, lost = build_file(name)
    assert lost >= 4
    n = size(parts) if count == "read" else size(parts) - lost - 1
    parts = with_se01(parts, f"{n}{suffix}")
    error = COUNTS["right" if count == "read" else "stale"]
    found = refusal_or_loss(parts, error)
    assert sorted(found) == sorted([misplaced, f"{lost} {OTHERS}"])
    named = [s for s in set_errors(parts) if s.startswith("IK3*")]
    assert len(named) == lost + 1


def test_the_loss_around_loop_2010bc_is_reported_in_full():
    parts, _, _ = no_patient_level(PATIENTS["4010_institutional"])
    assert reported(parts) == [
        (f"{SUBSCRIBER}.loop_2010bc", "PAT inside loop 2010BC is not allowed"),
        ("", f"5 {OTHERS}"),
    ]
    named = [s.split("*")[1] for s in set_errors(parts) if s.startswith("IK3*")]
    assert named == ["PAT", "NM1", "N3", "N4", "DMG", "REF"]


@every_837
@pytest.mark.parametrize("left_out", [0, 1, 2, 3])
@pytest.mark.parametrize("suffix", ["", ".0"], ids=["whole", "decimal"])
def test_misplaced_segments_are_not_counted_as_lost_another_way(name, left_out, suffix):
    # two of one name in one loop, and one in a loop below it
    parts = insert_after(sample(name), "CLM*", TRN, TRN)
    parts = insert_after(parts, "LX*", TRN)
    n = size(parts)
    parts = with_se01(parts, f"{n - left_out}{suffix}")
    expected = [IN_CLAIM, "TRN inside loop 2400 is not allowed"]
    if left_out in (1, 2):  # neither every segment nor every one placed
        expected.append(f"SE segment count {n - left_out} != actual count {n}")
    # 3 left out: SE01 is the number the model kept
    found = refusal_or_loss(parts, COUNTS["stale" if left_out == 3 else "right"])
    assert sorted(found) == sorted(expected)
    assert [s for s in set_errors(parts) if s.startswith("IK3*")] == ik3_of(parts, TRN)


@every_837
@pytest.mark.parametrize(
    "prefix, value, words",
    [("HL*2*", "7", "names parent '7'"), ("CLM*", "7.77", "CLM02")],
    ids=["hl_parent", "claim_total"],
)
@every_se01
def test_another_wrong_value_is_listed_once_however_se01_counts(
    name, prefix, value, words, se01
):
    parts = edit_first(sample(name), prefix, 2, value)
    parts = with_strays(parts, {"CLM*": "2300"})
    parts = with_se01(parts, se01(size(parts)))
    found = refusal(parts)
    assert len(found) == 2
    assert found.count(IN_CLAIM) == 1
    assert len([m for m in found if words in m]) == 1


@every_837
def test_a_wrong_count_and_a_wrong_hl_parent_are_each_listed_once(name):
    parts = with_strays(edit_first(sample(name), "HL*2*", 2, "7"), {"CLM*": "2300"})
    found = refusal(with_se01(parts, "99"))
    assert len(found) == 3
    for words in (IN_CLAIM, f"99 != actual count {size(parts)}", "names parent '7'"):
        assert len([m for m in found if words in m]) == 1, found


# --- the 999 for a misplaced segment in a 271 ------------------------------

NM1_2120 = "NM1*P3*1*ROE*RICHARD****SV*PROV001"
IN_271 = {
    "after_the_2120_name": ["LS*2120", NM1_2120, None, "LE*2120"],
    "after_a_second_2120_name": ["LS*2120", NM1_2120, NM1_2120, None, "LE*2120"],
    "in_the_envelope": ["LS*2120", None, NM1_2120, "LE*2120"],
    "after_le": ["LS*2120", NM1_2120, "LE*2120", None],
}


@pytest.mark.parametrize("block", IN_271.values(), ids=IN_271.keys())
@pytest.mark.parametrize(
    "segment",
    ["REF*6P*INVENTED1", "DTP*291*D8*20260101", "MSG*INVENTED TEXT"],
    ids=["REF", "DTP", "MSG"],
)
@pytest.mark.parametrize("level", ["C", "D"])
def test_the_999_names_a_misplaced_271_segment(level, segment, block):
    body = entity(level, EB, *(segment if s is None else s for s in block))
    parts = segments_of(build("271", body)[0])
    position = parts.index(segment) - index_of(parts, "ST*") + 1
    assert set_errors(parts) == [
        f"IK3*{segment.split('*')[0]}*{position}**2",
        "IK5*R*5",
    ]


# --- loops built in Python -------------------------------------------------


def first_line(name: str):
    (model,) = read(sample(name))
    subscriber = model.loop_2000a[0].loop_2000b[0]
    if not subscriber.loop_2300:
        subscriber = subscriber.loop_2000c[0]
    return subscriber.loop_2300[0].loop_2400[0]


def parts_of(loop) -> dict:
    return {field: getattr(loop, field) for field in type(loop).model_fields}


@every_837
@pytest.mark.parametrize("empty", [None, [], {}, ""], ids=repr)
def test_an_empty_value_for_a_segment_the_loop_has_no_field_for_is_ignored(name, empty):
    line = first_line(name)
    assert type(line)(**parts_of(line), trn_segment=empty).x12() == line.x12()


def single_use_segments():
    (remit,) = read(sample(REMIT))
    (inquiry,) = read(sample(INQUIRY))
    subscriber = inquiry.loop_2000a[0].loop_2000b[0].loop_2000c[0].loop_2100c
    return {
        "BPR": (remit.header, "bpr_segment"),
        "TRN": (remit.header, "trn_segment"),
        "MOA": (remit.loop_2000[1].loop_2100[0], "moa_segment"),
        "MIA": (remit.loop_2000[0].loop_2100[0], "mia_segment"),
        "SV1": (first_line(PRO), "sv1_segment"),
        "SV1_4010": (first_line(PRO_4010), "sv1_segment"),
        "SV2": (first_line(INST), "sv2_segment"),
        "SV3": (first_line(DENTAL), "sv3_segment"),
        "DMG": (subscriber, "dmg_segment"),
    }


@pytest.mark.parametrize("form", ["empty", "segment", "record"])
@pytest.mark.parametrize(
    "segment",
    ["BPR", "TRN", "MOA", "MIA", "SV1", "SV1_4010", "SV2", "SV3", "DMG"],
)
def test_a_list_that_repeats_nothing_is_refused_but_not_called_repeated(segment, form):
    loop, field = single_use_segments()[segment]
    held = getattr(loop, field)
    value = {"empty": [], "segment": [held], "record": [held.model_dump()]}[form]
    with pytest.raises(ValidationError) as caught:
        type(loop)(**{**parts_of(loop), field: value})
    assert [e["loc"] for e in caught.value.errors()] == [(field,)]
    assert "repeated" not in str(caught.value)


# --- a segment that may appear only once -----------------------------------

REMIT = "835_005010X221A1/medicare-part-a.835"
INQUIRY = "270_005010X279A1/generated-mixed-members.270"
BENEFIT = "271_005010X279A1/dependent-health-benefit-check.271"
STATUS_REQUEST = "276_005010X212/claim-level-status.276"
STATUS = "277_005010X212/claim-level-status.277"
CLAIM_ACK = "277_005010X214/rejected-service-line.277"
ENROLLMENT = "834_005010X220A1/two-employers.834"
ACK = "999_005010X231A1/partially-accepted.999"

SUBSCRIBER = "loop_2000a.0.loop_2000b.0"
CLAIM = f"{SUBSCRIBER}.loop_2300.0"  # the patient is the subscriber
PATIENT_CLAIM = f"{SUBSCRIBER}.loop_2000c.0.loop_2300.0"

# the sample, the segment doubled (the first that starts so), its location
REPEATS = {
    "835_bpr": (REMIT, "BPR*", "header.bpr_segment"),
    "835_moa": (REMIT, "MOA*", "loop_2000.1.loop_2100.0.moa_segment"),
    "835_trn": (REMIT, "TRN*", "header.trn_segment"),
    "835_payer_n3": (REMIT, "N3*", "loop_1000a.n3_segment"),
    "835_ts3": (REMIT, "TS3*", "loop_2000.0.ts3_segment"),
    "835_mia": (REMIT, "MIA*", "loop_2000.0.loop_2100.0.mia_segment"),
    "837p_bht": (PRO, "BHT*", "header.bht_segment"),
    "837p_n3": (PRO, "N3*", "loop_2000a.0.loop_2010aa.n3_segment"),
    "837p_prv": (PRO, "PRV*PE*", f"{PATIENT_CLAIM}.loop_2310b.prv_segment"),
    "837p_oi": (PRO, "OI*", f"{PATIENT_CLAIM}.loop_2320.0.oi_segment"),
    "837p_sv1": (PRO, "SV1*", f"{PATIENT_CLAIM}.loop_2400.0.sv1_segment"),
    "837i_cl1": (INST, "CL1*", f"{CLAIM}.cl1_segment"),
    "837d_sv3": (DENTAL, "SV3*", f"{CLAIM}.loop_2400.0.sv3_segment"),
    "837d_dtp": (DENTAL, "DTP*573*", f"{CLAIM}.loop_2400.0.loop_2430.0.dtp_segment"),
    "270_dmg": (INQUIRY, "DMG*", f"{SUBSCRIBER}.loop_2000c.0.loop_2100c.dmg_segment"),
    "271_ins": (
        BENEFIT,
        "INS*",
        f"{SUBSCRIBER}.loop_2000c.0.loop_2000d.0.loop_2100d.ins_segment",
    ),
    "276_amt": (
        STATUS_REQUEST,
        "AMT*",
        f"{SUBSCRIBER}.loop_2000c.0.loop_2000d.0.loop_2200d.0.amt_segment",
    ),
    "277_dtp": (
        STATUS,
        "DTP*",
        f"{SUBSCRIBER}.loop_2000c.0.loop_2000d.0.loop_2200d.0.dtp_segment",
    ),
    "277ca_trn": (
        CLAIM_ACK,
        "TRN*1*0",
        f"{SUBSCRIBER}.loop_2000c.0.loop_2200c.trn_segment",
    ),
    "834_bgn": (ENROLLMENT, "BGN*", "header.bgn_segment"),
    "834_dmg": (ENROLLMENT, "DMG*", "loop_2000.0.loop_2100a.dmg_segment"),
    "999_ik5": (ACK, "IK5*", "loop_2000.0.ik5_segment"),
    "4010i_cl1": (INST_4010, "CL1*", f"{CLAIM}.cl1_segment"),
    "4010i_dmg": (INST_4010, "DMG***F", f"{CLAIM}.loop_2320.0.dmg_segment"),
    "4010p_sbr": (PRO_4010, "SBR*P*", f"{SUBSCRIBER}.sbr_segment"),
    "4010p_cr2": (PRO_4010, "CR2*", f"{PATIENT_CLAIM}.cr2_segment"),
    "4010p_sv1": (PRO_4010, "SV1*", f"{PATIENT_CLAIM}.loop_2400.0.sv1_segment"),
}
repeat_cases = pytest.mark.parametrize("case", REPEATS.values(), ids=REPEATS.keys())


def doubled(name: str, prefix: str) -> List[str]:
    parts = sample(name)
    return insert_after(parts, prefix, parts[index_of(parts, prefix)])


def repeated(segment_name: str) -> str:
    return f"{segment_name} segment is repeated; it may appear only once"


@both_counts
@repeat_cases
def test_a_repeated_segment_is_reported_in_words_at_its_place(case, count):
    name, prefix, location = case
    parts = with_count(doubled(name, prefix), count)
    assert reported(parts) == [(location, repeated(prefix.split("*")[0]))]


@repeat_cases
def test_a_repeated_segment_raises_a_validation_error_without_its_values(case):
    parts = recount(doubled(case[0], case[1]))
    with pytest.raises(ValidationError) as caught:
        read(parts)
    assert_not_quoted(str(caught.value), parts[index_of(parts, case[1])])


def test_a_segment_given_three_times_is_reported_once():
    parts = sample(PRO)
    sv1 = parts[index_of(parts, "SV1*")]
    parts = recount(insert_after(parts, "SV1*", sv1, sv1))
    assert reported(parts) == [(REPEATS["837p_sv1"][2], repeated("SV1"))]


def test_a_repeated_4010_bpr_is_reported_in_words():
    (remit,) = read(sample(REMIT))
    record = remit.header.bpr_segment.model_dump()
    assert Bpr4010.model_validate(record).segment_name == "BPR"
    with pytest.raises(ValidationError) as caught:
        Bpr4010.model_validate([record, record])
    (error,) = caught.value.errors()
    assert error["msg"] == f"Value error, {repeated('BPR')}"


# A segment the samples do not hold: accepted once, refused twice.
ADDED = {
    "4010_institutional_moa": (
        sample(INST_4010),
        "OI*",
        "MOA***MA01",
        f"{CLAIM}.loop_2320.0.moa_segment",
    ),
    "4010_professional_moa": (
        sample(PRO_4010),
        "SBR*S*",
        "MOA***MA01",
        f"{PATIENT_CLAIM}.loop_2320.0.moa_segment",
    ),
    "835_rdm": (
        segments_of(generate.generate_835(seed=1, claims=3)),
        "N1*PE*",
        "RDM*EM*INVENTED NAME*REMIT@EXAMPLE.TEST",
        "loop_1000b.rdm_segment",
    ),
}


@pytest.mark.parametrize("case", ADDED.values(), ids=ADDED.keys())
def test_a_single_use_segment_is_accepted_once_and_reported_twice(case):
    parts, anchor, segment, location = case
    once = recount(insert_after(parts, anchor, segment))
    assert check(join(once), allow_paths=False).valid is True
    twice = recount(insert_after(parts, anchor, segment, segment))
    assert reported(twice) == [(location, repeated(segment.split("*")[0]))]


SWEPT = [
    *(REMIT, INQUIRY, BENEFIT, STATUS_REQUEST, STATUS, CLAIM_ACK, ENROLLMENT, ACK),
    *(PRO, INST, DENTAL, INST_4010, PRO_4010),
]


@pytest.mark.parametrize("name", SWEPT)
def test_no_repeated_segment_is_reported_as_a_type_problem(name):
    parts = sample(name)
    unclear = []
    for i in range(index_of(parts, "ST*") + 1, index_of(parts, "SE*")):
        edited = recount(parts[: i + 1] + parts[i:])
        for problem in check(join(edited), allow_paths=False).problems:
            if "valid dictionary" in problem.message:
                unclear.append((problem.location, problem.message))
    assert unclear == []


def test_a_model_can_be_validated_again_and_rebuilt_from_its_parts():
    for name in SWEPT:
        (model,) = read(sample(name))
        assert type(model).model_validate(model).x12() == model.x12()
        parts = {field: getattr(model, field) for field in type(model).model_fields}
        assert type(model)(**parts).x12() == model.x12()


# --- lenient reading of an 835 ---------------------------------------------

CLAIMS = [
    ("PCN000001", "loop_2000.0.loop_2100.0"),
    ("PCN000002", "loop_2000.0.loop_2100.1"),
    ("PCN000003", "loop_2000.1.loop_2100.0"),
]


def claim_index(parts: List[str], claim: int) -> int:
    return [i for i, s in enumerate(parts) if s.startswith("CLP*")][claim]


def remittance() -> List[str]:
    """Three claims: two under the first LX, one under the second."""
    parts = segments_of(generate.generate_835(seed=1, claims=3))
    i = claim_index(parts, 2)
    return recount(parts[:i] + ["LX*2"] + parts[i:])


def replace(parts: List[str], prefix: str, segment: str) -> List[str]:
    out = list(parts)
    out[index_of(out, prefix)] = segment
    return out


def unbalance(parts: List[str], claim: int) -> List[str]:
    i = claim_index(parts, claim)
    fields = parts[i].split("*")
    fields[4] = str(round(float(fields[4]) + 1, 2))
    return parts[:i] + ["*".join(fields)] + parts[i + 1 :]


def lenient(parts: List[str]) -> Tuple[list, List[RowError]]:
    errors: List[RowError] = []
    rows = read_lines(join(parts), allow_paths=False, strict=False, errors=errors)
    return rows, errors


def bad_header() -> List[str]:
    return replace(remittance(), "BPR*", "BPR*I*ABC*C*CHK************20260101")


def bad_payer() -> List[str]:
    return recount([s for s in remittance() if not s.startswith("N4*")])


def bad_payee() -> List[str]:
    n4 = "N4*INVENTEDTOWN*IL*62701"
    return recount(insert_after(remittance(), "N1*PE*", n4, n4))


def bad_footer() -> List[str]:
    return replace(remittance(), "SE*", "SE*X*0001")


def bad_header_and_footer() -> List[str]:
    return replace(bad_header(), "SE*", "SE*X*0001")


def stray_in_the_header() -> List[str]:
    return recount(insert_after(remittance(), "TRN*", "SV1*HC:99213*10*UN*1***1"))


# the file, and where each problem outside the claims is reported
OUTSIDE = {
    "header": (bad_header, ["header.bpr_segment"]),
    "payer": (bad_payer, ["loop_1000a.n4_segment"]),
    "payee": (bad_payee, ["loop_1000b.n4_segment"]),
    "footer": (bad_footer, ["footer.se_segment.transaction_segment_count"]),
    "header_and_footer": (
        bad_header_and_footer,
        ["header.bpr_segment", "footer.se_segment.transaction_segment_count"],
    ),
    "header_stray": (stray_in_the_header, ["header"]),
}
outside_cases = pytest.mark.parametrize("case", OUTSIDE.values(), ids=OUTSIDE.keys())


def test_the_generated_remittance_is_as_these_tests_assume():
    rows, errors = lenient(remittance())
    assert errors == []
    assert list(dict.fromkeys(r["patient_control_number"] for r in rows)) == [
        number for number, _ in CLAIMS
    ]


# A guard: this much was reported before too.
@outside_cases
def test_a_problem_outside_the_claims_is_reported_once_and_returns_no_rows(case):
    build, locations = case
    with pytest.raises((ValueError, X12LostSegmentsException)):
        read_lines(join(build()), allow_paths=False)
    rows, errors = lenient(build())
    assert rows == []
    assert [e.location for e in errors if e.claim is None] == locations


@outside_cases
def test_every_claim_left_out_is_named_when_the_problem_is_outside(case):
    _, errors = lenient(case[0]())
    named = [e for e in errors if e.claim is not None]
    assert [(e.claim, e.location) for e in named] == CLAIMS
    for error in named:
        assert (error.transaction, error.control_number) == (1, "0001")
        assert error.message.strip()
        for value in ("PCN0", "WILSON", "MILLER", "JONES", "ABC", "INVENTEDTOWN"):
            assert value not in error.message


def errors_of(errors: List[RowError], number: str) -> List[RowError]:
    return [e for e in errors if e.claim == number]


def test_a_claim_under_a_bad_lx_lists_its_own_errors_too():
    parts = replace(remittance(), "LX*1", "LX*X")
    _, plain = lenient(parts)
    (lx_reason,) = errors_of(plain, "PCN000002")

    rows, errors = lenient(unbalance(parts, 1))
    assert {r["patient_control_number"] for r in rows} == {"PCN000003"}
    second = errors_of(errors, "PCN000002")
    assert all(e.location.startswith(CLAIMS[1][1]) for e in second)
    messages = [e.message for e in second]
    assert messages.count(lx_reason.message) == 1
    assert len([m for m in messages if "balance the claim" in m]) == 1, messages
    # the other claim under that LX has no error of its own
    assert [e.message for e in errors_of(errors, "PCN000001")] == [lx_reason.message]


def test_a_claim_with_an_error_under_a_good_lx_lists_only_its_own():
    _, errors = lenient(unbalance(remittance(), 1))
    (error,) = errors_of(errors, "PCN000002")
    assert "balance the claim" in error.message


def test_a_reason_shared_by_an_lx_and_its_claim_is_listed_once_per_claim():
    stray_line = "SV1*HC:99213*10*UN*1***1"
    parts = insert_after(remittance(), "LX*1", "CAS*CO*45*100")
    parts = recount(insert_after(parts, "CLP*PCN000001*", stray_line))
    rows, errors = lenient(parts)
    assert {r["patient_control_number"] for r in rows} == {"PCN000003"}
    for number, location in CLAIMS[:2]:
        (error,) = errors_of(errors, number)
        assert error.location == location
        assert "could not be placed" in error.message
