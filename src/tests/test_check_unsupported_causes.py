"""
``check`` must name the real cause when the reader refuses a file the library
does not support, and keep the envelope message for a broken ISA segment.

The reader raises ``KeyError`` with its own message for an unknown segment, for
a transaction set it does not model and for a version it has no guide for.
``check`` used to catch every ``KeyError`` and report an incomplete envelope,
which sends the user to the wrong place in the file.

Every input is a generated 835 with one inline change. The unchanged file and a
truncated ISA segment are the controls.
"""

import pytest

from x12sdk.generate import generate_835
from x12sdk.validation import CheckResult, Problem, check, main

ENVELOPE = "envelope is incomplete"


def segments() -> list:
    text = generate_835(seed=7, claims=1)
    return [s for s in text.replace("\r", "").replace("\n", "").split("~") if s]


def join(parts: list) -> str:
    return "~".join(parts) + "~"


def with_unknown_segment() -> str:
    parts = segments()
    at = next(i for i, s in enumerate(parts) if s.startswith("BPR"))
    return join(parts[: at + 1] + ["ZZZ*1"] + parts[at + 1 :])


def with_trailing_segment() -> str:
    return join(segments()) + "ZZZ*1~"


def with_gs08(version: str) -> str:
    parts = []
    for s in segments():
        if s.startswith("GS*"):
            fields = s.split("*")
            fields[8] = version
            s = "*".join(fields)
        parts.append(s)
    return join(parts)


def with_unsupported_transaction_set() -> str:
    parts = []
    for s in segments():
        if s.startswith("ST*"):
            fields = s.split("*")
            fields[1] = "999"
            s = "*".join(fields)
        parts.append(s)
    return join(parts)


# (builder, text the message must contain)
CAUSES = {
    "unknown_segment": (with_unknown_segment, "ZZZ"),
    "trailing_segment_after_iea": (with_trailing_segment, "ZZZ"),
    # The library quotes a version only when it has the shape of a real one.
    "gs08_not_a_version_shape": (lambda: with_gs08("999999X999A9"), "is not supported"),
    "gs08_real_shape_unsupported": (lambda: with_gs08("005010X999"), "005010X999"),
    "unsupported_transaction_set": (with_unsupported_transaction_set, "999"),
}
CASES = pytest.mark.parametrize("build,named", list(CAUSES.values()), ids=list(CAUSES))


@CASES
def test_check_names_the_real_cause(build, named):
    result = check(build())
    assert isinstance(result, CheckResult)
    assert result.valid is False
    assert result.problems
    assert all(isinstance(p, Problem) for p in result.problems)
    assert any(named in p.message for p in result.problems)


@CASES
def test_check_does_not_blame_the_envelope(build, named):
    result = check(build())
    assert result.valid is False
    assert not any(ENVELOPE in p.message for p in result.problems)


@CASES
def test_command_prints_the_cause_without_a_traceback(build, named, tmp_path, capfd):
    path = tmp_path / "bad.edi"
    path.write_text(build())
    code = main([str(path)])
    captured = capfd.readouterr()
    assert code == 1
    assert "INVALID" in captured.out
    assert named in captured.out
    assert ENVELOPE not in captured.out
    assert "Traceback" not in captured.err


def test_truncated_isa_still_gets_the_envelope_message():
    result = check("ISA*00*          *00*          *30*SYNTH")
    assert result.valid is False
    assert any(ENVELOPE in p.message for p in result.problems)
    assert any(p.where == "ISA segment" for p in result.problems)


def test_valid_file_is_still_valid():
    result = check(join(segments()))
    assert result.valid is True
    assert result.problems == []
    assert [t.transaction_set for t in result.transactions] == ["835"]


def with_segment_named(name: str) -> str:
    parts = segments()
    at = next(i for i, s in enumerate(parts) if s.startswith("BPR"))
    return join(parts[: at + 1] + [name + "*1"] + parts[at + 1 :])


HOSTILE_NAMES = {
    "name_200_chars": "QWXYZ" * 40,
    "name_with_control_characters": "ZQ\x01\x02\x1b[31mHOSTILEQ",
}


@pytest.mark.parametrize("name", list(HOSTILE_NAMES.values()), ids=list(HOSTILE_NAMES))
def test_hostile_segment_name_is_not_echoed(name):
    result = check(with_segment_named(name))
    assert result.valid is False
    assert result.problems
    assert not any(
        "QWXYZ" in p.message or "HOSTILEQ" in p.message for p in result.problems
    )
    assert not any(ENVELOPE in p.message for p in result.problems)


HOSTILE_VERSIONS = {
    "version_300_chars": "VQWXYZ" * 50,
    "version_with_newline": "HOSTILEV\nSECONDLINE",
}


@pytest.mark.parametrize(
    "version", list(HOSTILE_VERSIONS.values()), ids=list(HOSTILE_VERSIONS)
)
def test_hostile_gs08_value_is_not_echoed(version):
    result = check(with_gs08(version))
    assert result.valid is False
    assert result.problems
    assert not any(
        "VQWXYZ" in p.message or "HOSTILEV" in p.message or "SECONDLINE" in p.message
        for p in result.problems
    )
    assert not any(ENVELOPE in p.message for p in result.problems)


def test_st01_that_is_not_three_digits_keeps_the_envelope_message():
    parts = [
        "ST*!@#*" + s.split("*", 2)[2] if s.startswith("ST*") else s for s in segments()
    ]
    result = check(join(parts))
    assert result.valid is False
    assert any(ENVELOPE in p.message for p in result.problems)
