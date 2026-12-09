"""
Hardening of the 999/TA1 builder and of the 999 and 277CA models, from the
2026-12-06 security review.

Pinned here:
- errors in one set are merged in linear time;
- a group holding segments outside any set is rejected (AK9 R, AK904 0),
  never reported as accepted;
- a received ISA qualifier or ID that can't be written back gets a TA1 note
  (005 to 008) and a placeholder in the reply, instead of crashing either
  builder;
- only printable ASCII without the reply's delimiters is copied into a reply:
  no control characters, other scripts or bidirectional overrides;
- AK203 is left empty when the set is rejected for its version (I6);
- the 999 model refuses verdicts that disagree: AK9 A with a rejected set,
  AK9 R counting accepted sets, AK9 P accepting none or all, and IK5 A
  listing segment errors;
- the 277CA model refuses a loop whose STC03 statuses disagree.

Every input is generated or a synthetic sample, edited inline.
"""

import datetime
import os
import time

import pytest
from pydantic import ValidationError

from x12sdk.acknowledge import (
    _merge,
    _SegmentError,
    _SetResult,
    acknowledge_999,
)
from x12sdk.io import X12ModelReader

from .support import resources_directory
from .test_acknowledge import (
    answer,
    claims,
    index_of,
    join,
    set_element,
    ta1,
    two_sets,
)

WHEN = datetime.datetime(2026, 12, 7, 9, 30)


def test_merge_is_linear():
    result = _SetResult(
        code="837", control_number="0001", implementation=None, accepted=False
    )
    started = time.perf_counter()
    for position in range(1, 40_001):
        _merge(result, _SegmentError("NM1", position, None, "8"))
        _merge(
            result, _SegmentError("NM1", position, None, "8", elements=[(2, None, "7")])
        )
    assert time.perf_counter() - started < 2.0
    assert len(result.segment_errors) == 40_000
    assert result.segment_errors[0].elements == [(2, None, "7")]


def test_data_between_sets_rejects_the_group():
    parts = two_sets(bad_second=False)
    se = index_of(parts, "SE*")
    stray = parts[index_of(parts, "NM1*IL") : index_of(parts, "NM1*IL") + 1]
    parts[se + 1 : se + 1] = stray
    found = answer(join(parts))
    assert [s for s in found if s.startswith("IK5")] == ["IK5*A", "IK5*A"]
    (ak9,) = [s for s in found if s.startswith("AK9")]
    assert ak9.startswith("AK9*R*2*2*0")


def isa_with(position: int, value: str) -> str:
    """An 837P whose ISA element at position is replaced, keeping 106 characters."""
    parts = claims(1)
    fields = parts[0].split("*")
    width = len(fields[position])
    fields[position] = value.ljust(width)[:width] if position in (6, 8) else value
    parts[0] = "*".join(fields)
    return join(parts)


@pytest.mark.parametrize(
    "position, value, note",
    [
        (5, "Z!", "005"),
        (6, "A\x07BC", "006"),
        (6, "A", "006"),
        (7, "z1", "007"),
        (8, "‮EVIL", "008"),
    ],
)
def test_bad_isa_sender_or_receiver(position, value, note):
    x12 = isa_with(position, value)
    assert ta1(x12).endswith(f"*R*{note}")
    # the 999 is still built, with a placeholder instead of the bad value
    reply = acknowledge_999(x12, created=WHEN)
    if len(value.strip()) > 2:  # a letter or two is in any reply
        assert value.strip() not in reply
    with X12ModelReader(reply, allow_paths=False) as reader:
        assert len(list(reader.models())) == 1


@pytest.mark.parametrize("value", ["A\x00\x1d|", "ÄÖ€ ", "\x1b[31m01"])
def test_control_numbers_outside_printable_ascii_are_not_copied(value):
    parts = claims(1)
    set_element(parts, "ST*", 2, value)
    set_element(parts, "SE*", 2, value)
    found = answer(join(parts))
    assert all(value not in s for s in found)
    assert "AK2*837*0000" in " ".join(found)


def test_clm01_with_control_characters_is_not_named():
    parts = claims(1)
    set_element(parts, "CLM*", 1, "\x1d\x07‮EVIL")
    set_element(parts, "NM1*85", 2, "Q")  # an error inside the claim
    found = answer(join(parts))
    assert not any(s.startswith("CTX*CLM01") for s in found)
    assert all("EVIL" not in s for s in found)


def test_rejected_version_is_not_echoed():
    parts = claims(1)
    set_element(parts, "ST*", 3, "\x1b[31mX")
    found = answer(join(parts))
    (ak2,) = [s for s in found if s.startswith("AK2")]
    assert ak2 == "AK2*837*0001"
    assert any(s.startswith("IK5*R*I6") for s in found)


# --- the 999 model -----------------------------------------------------------


def read_999(text: str):
    with X12ModelReader(text, allow_paths=False) as reader:
        return list(reader.models())


def sample_999() -> str:
    path = os.path.join(
        resources_directory, "999_005010X231A1", "partially-accepted.999"
    )
    with open(path) as f:
        return f.read()


def test_sample_statuses_agree():
    assert len(read_999(sample_999())) == 1


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("AK9*P*3*3*2", "AK9*A*3*3*3", "AK901 A but not every set"),
        ("AK9*P*3*3*2", "AK9*R*3*3*1", "AK901 R .rejected. but AK904"),
        ("AK9*P*3*3*2", "AK9*P*3*3*3", "AK901 P"),
        ("AK9*P*3*3*2", "AK9*P*3*3*0", "AK901 P"),
        ("IK5*R*5", "IK5*A", "IK5 A .accepted. with segment errors"),
    ],
)
def test_999_verdicts_must_agree(old, new, message):
    text = sample_999()
    assert old in text
    with pytest.raises(ValidationError, match=message):
        read_999(text.replace(old, new, 1))


# --- the 277CA model ---------------------------------------------------------


def sample_277ca() -> str:
    path = os.path.join(
        resources_directory, "277_005010X214", "one-accepted-one-rejected.277"
    )
    with open(path) as f:
        return f.read()


@pytest.mark.parametrize(
    "anchor, added",
    [
        ("STC*A1:19:PR*20261205*WQ*275.00~\n", "STC*A3:496:41*20261205*U*275.00~\n"),
        ("STC*A2:20:PR*20261205*WQ*150.00~\n", "STC*A7:562:85*20261205*U*150.00~\n"),
    ],
)
def test_277ca_statuses_in_one_loop_must_agree(anchor, added):
    text = sample_277ca()
    assert anchor in text
    text = text.replace(anchor, anchor + added, 1).replace("SE*35*", "SE*36*")
    with pytest.raises(ValidationError, match="statuses disagree"):
        read_999(text)


def test_ak203_is_only_a_known_version():
    """Found by the property fuzzer: a set rejected for ST01 echoed ST03."""
    parts = claims(1)
    set_element(parts, "ST*", 1, "ZZZ")
    set_element(parts, "ST*", 3, "ZZMARKERZZ")
    found = answer(join(parts))
    assert all("ZZMARKERZZ" not in s for s in found)
    assert any(s.startswith("IK5*R*6") for s in found)
