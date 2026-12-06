"""
A file must never parse as valid while losing segments or transaction sets.

Pinned here:
- a segment the loops cannot place is refused, whatever SE01 says: a
  missing HL no longer moves the next patient's claims under the patient
  before it (277CA, 837P), and a repeated name segment no longer replaces the
  first one (834, 835);
- a sweep over every generated transaction type: deleting or duplicating any
  one segment, with SE01 set to any nearby count, either fails to read or
  reads back with every segment it was given;
- the envelope: a set with no SE, an ST before the previous SE, a segment
  outside any set, wrong GE01/IEA01 counts, GE02/IEA02 that do not match
  GS06/ISA13, and input that ends inside a set, group or interchange are all
  refused with X12ParseException;
- none of these messages carries file content.

Every input is generated or is a synthetic sample under resources/.
"""

import os

import pytest

from x12sdk import generate
from x12sdk.io import X12ModelReader
from x12sdk.parsing import X12ParseException
from x12sdk.validation import check

from .support import resources_directory

MARKER = "ZZMARKERZZ"

GENERATED = {
    "270": lambda: generate.generate_270(seed=3, members=3),
    "271": lambda: generate.generate_271(seed=3, members=3),
    "276": lambda: generate.generate_276(seed=3, patients=3),
    "277": lambda: generate.generate_277(seed=3, patients=3),
    "834": lambda: generate.generate_834(seed=3, enrollees=3),
    "835": lambda: generate.generate_835(seed=3, claims=3),
    "837p": lambda: generate.generate_837p(seed=3, claims=3),
    "837i": lambda: generate.generate_837i(seed=3, claims=3),
    "837d": lambda: generate.generate_837d(seed=3, claims=3),
}


def segments_of(x12: str) -> list:
    return [s.strip() for s in x12.split("~") if s.strip()]


def join(segments: list) -> str:
    return "~\n".join(segments) + "~\n"


def with_se01(segments: list, count: int) -> list:
    out = list(segments)
    for i, segment in enumerate(out):
        if segment.startswith("SE*"):
            control = segment.split("*")[2]
            out[i] = f"SE*{count}*{control}"
    return out


def set_length(segments: list) -> int:
    start = next(i for i, s in enumerate(segments) if s.startswith("ST*"))
    end = next(i for i, s in enumerate(segments) if s.startswith("SE*"))
    return end - start + 1


def read_all(x12: str) -> list:
    with X12ModelReader(x12, allow_paths=False) as reader:
        return list(reader.models())


def written_segments(models: list) -> int:
    return sum(len(segments_of(m.x12())) for m in models)


# --- the reported cases ---------------------------------------------------


def test_missing_patient_hl_in_277ca_is_refused():
    path = os.path.join(
        resources_directory, "277_005010X214", "one-accepted-one-rejected.277"
    )
    with open(path) as f:
        text = f.read()
    text = text.replace("HL*5*3*PT~\n", "")
    for count in range(31, 36):
        attempt = text.replace("SE*35*", f"SE*{count}*")
        assert not check(attempt, allow_paths=False).valid, count
    with pytest.raises(X12ParseException, match="could not be placed"):
        read_all(text.replace("SE*35*", "SE*33*"))


def test_missing_hl_in_837p_does_not_move_claims():
    segments = segments_of(generate.generate_837p(seed=3, claims=3))
    hl = [i for i, s in enumerate(segments) if s.startswith("HL*")]
    for index in hl[1:]:
        cut = segments[:index] + segments[index + 1 :]
        length = set_length(cut)
        for count in range(length - 6, length + 1):
            result = check(join(with_se01(cut, count)), allow_paths=False)
            assert not result.valid, (segments[index], count)


@pytest.mark.parametrize(
    "name, prefix",
    [("834", "NM1*IL*"), ("835", "N1*PR*"), ("835", "N1*PE*")],
)
def test_repeated_name_segment_does_not_replace_the_first(name, prefix):
    segments = segments_of(GENERATED[name]())
    index = next(i for i, s in enumerate(segments) if s.startswith(prefix))
    doubled = segments[: index + 1] + [segments[index]] + segments[index + 1 :]
    length = set_length(doubled)
    for count in range(length - 2, length + 1):
        assert not check(join(with_se01(doubled, count)), allow_paths=False).valid


# --- the sweep ---------------------------------------------------------------


@pytest.mark.parametrize("name", sorted(GENERATED))
@pytest.mark.parametrize("change", ["delete", "duplicate"])
def test_no_segment_is_lost_silently(name, change):
    """
    Every one-segment change inside the first transaction set either fails to
    read or reads back with all of its segments.
    """
    segments = segments_of(GENERATED[name]())
    start = next(i for i, s in enumerate(segments) if s.startswith("ST*"))
    end = next(i for i, s in enumerate(segments) if s.startswith("SE*"))
    for index in range(start + 1, end):
        if change == "delete":
            changed = segments[:index] + segments[index + 1 :]
        else:
            changed = segments[: index + 1] + [segments[index]] + segments[index + 1 :]
        given = sum(
            1 for s in changed if s.split("*")[0] not in ("ISA", "GS", "GE", "IEA")
        )
        length = set_length(changed)
        for count in (length - 1, length):
            try:
                models = read_all(join(with_se01(changed, count)))
            except (ValueError, X12ParseException):
                continue
            assert written_segments(models) == given, (segments[index], count)


# --- the envelope ------------------------------------------------------------


def two_sets() -> list:
    """An 835 interchange with two transaction sets in one group."""
    first = segments_of(generate.generate_835(seed=1, claims=1))
    second = segments_of(generate.generate_835(seed=2, claims=1))
    st = next(i for i, s in enumerate(second) if s.startswith("ST*"))
    se = next(i for i, s in enumerate(second) if s.startswith("SE*"))
    body = [
        s.replace("*0001", "*0002", 1) if s.startswith(("ST*", "SE*")) else s
        for s in second[st : se + 1]
    ]
    ge = next(i for i, s in enumerate(first) if s.startswith("GE*"))
    combined = first[:ge] + body + first[ge:]
    gs06 = next(s for s in combined if s.startswith("GS*")).split("*")[6]
    combined[combined.index(first[ge])] = f"GE*2*{gs06}"
    return combined


def test_two_sets_read():
    assert len(read_all(join(two_sets()))) == 2


def edit(segments, old_prefix, new=None):
    """Replaces (or with new=None, removes) the first segment starting with old_prefix."""
    index = next(i for i, s in enumerate(segments) if s.startswith(old_prefix))
    out = list(segments)
    if new is None:
        del out[index]
    else:
        out[index] = new(out[index]) if callable(new) else new
    return out


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda s: edit(s, "SE*"), "ST segment comes before the previous set's SE"),
        (
            lambda s: edit(s, "GE*", lambda g: "GE*5*" + g.split("*")[2]),
            "GE01 does not match the 2 transaction sets",
        ),
        (
            lambda s: edit(s, "GE*", lambda g: "GE*2*999"),
            "GE02 does not match",
        ),
        (
            lambda s: edit(s, "IEA*", lambda g: "IEA*2*" + g.split("*")[2]),
            "IEA01 does not match the 1 functional group",
        ),
        (
            lambda s: edit(s, "IEA*", lambda g: "IEA*1*000000999"),
            "IEA02 does not match the ISA13",
        ),
        (lambda s: s[:-3], "ends inside a transaction set"),
        (lambda s: s[:-2], "ends before the functional group's GE"),
        (lambda s: s[:-1], "ends before the interchange's IEA"),
        (lambda s: s[:-1] + [s[0]], "ISA segment comes before the previous IEA"),
        (lambda s: s[:3] + [s[1]] + s[3:], "GS segment comes before the open set's SE"),
        (lambda s: s[:-2] + [s[1], s[-1]], "GS segment comes before the previous GE"),
        (lambda s: s[:-1] + [s[-2], s[-1]], "GE segment has no GS"),
        (lambda s: s[:-3] + [s[-1]], "interchange ends .IEA. while a transaction set"),
        (lambda s: s[:-2] + [s[-1]], "interchange ends .IEA. before the group's GE"),
        (lambda s: s[:2] + ["BPR*I*0*C*NON"] + s[2:], "outside any transaction set"),
        (
            lambda s: edit(s, "GE*", lambda g: f"REF*EV*{MARKER}~{g}"),
            "outside any transaction set",
        ),
    ],
)
def test_envelope_problems_are_refused(change, message):
    x12 = join(change(two_sets()))
    with pytest.raises(X12ParseException, match=message) as caught:
        read_all(x12)
    assert MARKER not in str(caught.value)
    result = check(x12, allow_paths=False)
    assert not result.valid
    assert all(MARKER not in p.message for p in result.problems)


def test_set_with_no_se_before_ge_is_refused():
    segments = two_sets()
    se = [i for i, s in enumerate(segments) if s.startswith("SE*")][-1]
    del segments[se]
    with pytest.raises(X12ParseException, match="GE.*has no SE"):
        read_all(join(segments))


# --- the 999 ---------------------------------------------------------------


def acknowledgment_lines(x12: str) -> list:
    from x12sdk.acknowledge import acknowledge_999

    reply = acknowledge_999(x12, allow_paths=False)
    return [s.strip() for s in reply.split("~") if s.strip()]


def test_999_names_the_segment_the_model_would_lose():
    segments = segments_of(generate.generate_837p(seed=1, claims=1))
    hi = next(i for i, s in enumerate(segments) if s.startswith("HI*"))
    # PER has no place in the claim loop; NTE and AMT do
    changed = (
        segments[: hi + 1] + ["NTE*ADD*NOTE", "PER*IC*X*TE*1"] + segments[hi + 1 :]
    )
    lines = acknowledgment_lines(join(with_se01(changed, set_length(changed))))
    st = next(i for i, s in enumerate(changed) if s.startswith("ST*"))
    position = changed.index("PER*IC*X*TE*1") - st + 1
    assert f"IK3*PER*{position}**2" in lines
    assert "IK5*R*5" in lines
    assert not any(line.startswith("IK3*NTE") for line in lines)


@pytest.mark.parametrize("name", ["837p", "837i", "837d"])
@pytest.mark.parametrize("change", ["delete", "duplicate"])
def test_999_never_accepts_a_set_that_loses_segments(name, change):
    """A set the 999 accepts reads back with every segment it was given."""
    segments = segments_of(GENERATED[name]())
    start = next(i for i, s in enumerate(segments) if s.startswith("ST*"))
    end = next(i for i, s in enumerate(segments) if s.startswith("SE*"))
    for index in range(start + 1, end):
        if change == "delete":
            changed = segments[:index] + segments[index + 1 :]
        else:
            changed = segments[: index + 1] + [segments[index]] + segments[index + 1 :]
        x12 = join(with_se01(changed, set_length(changed)))
        if "IK5*A" not in acknowledgment_lines(x12):
            continue
        given = sum(
            1 for s in changed if s.split("*")[0] not in ("ISA", "GS", "GE", "IEA")
        )
        assert written_segments(read_all(x12)) == given, segments[index]


def test_999_names_the_lost_segment_when_se01_matches_the_model():
    segments = segments_of(generate.generate_837p(seed=1, claims=1))
    hi = next(i for i, s in enumerate(segments) if s.startswith("HI*"))
    changed = segments[: hi + 1] + ["PER*IC*X*TE*1"] + segments[hi + 1 :]
    # SE01 counts what the model holds, one fewer than were sent
    lines = acknowledgment_lines(join(with_se01(changed, set_length(changed) - 1)))
    st = next(i for i, s in enumerate(changed) if s.startswith("ST*"))
    position = changed.index("PER*IC*X*TE*1") - st + 1
    assert f"IK3*PER*{position}**2" in lines
    assert any(line.startswith("IK5*R*5*4") for line in lines)
