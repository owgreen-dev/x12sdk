"""
The ``x12sdk`` command on a file it cannot read.

Pinned here, in the default, -m and -s modes:
- a refused file gives exit status 1 (unchanged), nothing on stdout, and on stderr the
  line "x12sdk: the file could not be read:" followed by one indented line per
  problem (location first where there is one), never a traceback;
- what -s accepts (it reads segments only) it still accepts;
- valid files print the same JSON, and usage errors are as before.

Every input is generated or invented, and edited inline.
"""

import errno
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import pytest

import x12sdk
from x12sdk import generate
from x12sdk.cli import main
from x12sdk.encoding import X12JsonEncoder
from x12sdk.io import X12ModelReader, X12SegmentReader

HEADER = "x12sdk: the file could not be read:"

MODES = [[], ["-m"], ["-s"]]
MODE_IDS = ["default", "model", "segment"]
MODEL_MODES = [[], ["-m"]]
MODEL_MODE_IDS = ["default", "model"]

# a name in the valid file, which no report of a problem has any reason to say
NAME = "ZZMARKERZZ"

VALID = "\n".join(
    [
        "ISA*03*9876543210*01*9876543210*30*000000005      "
        "*30*12345          *131031*1147*^*00501*000000907*1*T*:~",
        "GS*HS*000000005*54321*20131031*1147*1*X*005010X279A1~",
        "ST*270*1234*005010X279A1~",
        "BHT*0022*13*10001234*20060501*1319~",
        "HL*1**20*1~",
        "NM1*PR*2*ABC COMPANY*****PI*842610001~",
        "HL*2*1*21*1~",
        "NM1*1P*2*BONE AND JOINT CLINIC*****SV*2000035~",
        "HL*3*2*22*0~",
        "TRN*1*93175-012547*9877281234~",
        f"NM1*IL*1*{NAME}*ROBERT*B***MI*11122333301~",
        "DMG*D8*19430519~",
        "DTP*291*D8*20060501~",
        "EQ*30~",
        "SE*13*1234~",
        "GE*1*1~",
        "IEA*1*000000907~",
    ]
)


def edit(old: str, new: str, text: str = VALID) -> str:
    assert old in text
    return text.replace(old, new, 1)


def two_sets_second_invalid() -> str:
    start, end = VALID.index("ST*270"), VALID.index("GE*1*1~")
    second = VALID[start:end]
    second = edit("ST*270*1234*", "ST*270*1235*", second)
    second = edit("SE*13*1234~", "SE*13*1235~", second)
    second = edit("BHT*0022*", "BHT*9999*", second)
    return VALID[:end] + second + "GE*2*1~\nIEA*1*000000907~"


def unplaceable_segment() -> str:
    """An 835 holding an 837 service line, which no 835 loop has a place for."""
    parts = [s.strip() for s in generate.generate_835(seed=1, claims=3).split("~")]
    parts = [s for s in parts if s]
    trn = next(i for i, s in enumerate(parts) if s.startswith("TRN*"))
    parts.insert(trn + 1, f"SV1*HC:99213*10*UN*1***1*{NAME}")
    return "~\n".join(parts) + "~\n"


# Refused by every mode: (file text, words the report must hold)
REFUSED_BY_ALL = {
    "cut_isa": (VALID[:60], "ISA segment is incomplete"),
    "isa_one_short": (VALID[:105], "ISA segment is incomplete"),
    "repetition_separator": (edit("*^*00501*", "*A*00501*"), "ISA11"),
    "line_break_in_segment": (edit("BHT*", "BH\nT*"), "line break"),
    "control_character": (edit("BHT*", "BHT*\x07"), "control or invisible"),
    # no wording pinned: the current message does not say what is wrong
    "not_x12": ("hello world\n", ""),
    "empty_file": ("", ""),
}

# Refused when models are built; -s reads these.
REFUSED_BY_MODEL_MODES = {
    "ge01": (edit("GE*1*1~", "GE*9*1~"), "GE01"),
    "iea01": (edit("IEA*1*", "IEA*9*"), "IEA01"),
    "se02": (edit("SE*13*1234~", "SE*13*9999~"), "SE02"),
    "gs04": (edit("*20131031*1147*1*X*", "*2013*1147*1*X*"), "GS04"),
    "no_iea": (VALID[: VALID.index("IEA*")], "before the interchange's IEA"),
    "ends_inside_set": (VALID[: VALID.index("SE*")], "inside a transaction set"),
    "after_iea": (VALID + "ZZZ*1~", "after the interchange's IEA"),
    "unknown_segment": (edit("BHT*", "ZZZ*1~\nBHT*"), "Unsupported segment ZZZ"),
    "unsupported_version": (
        VALID.replace("005010X279A1", "005010X999A9"),
        "005010X999A9 is not supported",
    ),
    "unsupported_set": (
        edit("ST*270*", "ST*123*"),
        "Transaction set 123 (005010X279A1) is not supported",
    ),
    "lost_segments": (unplaceable_segment(), "could not be placed"),
}


def run(capsys, *argv: str) -> Tuple[Optional[int], str, str]:
    """main() as the console script runs it: (exit status, stdout, stderr)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "argv", ["x12sdk", *argv])
        try:
            code = main()
        except SystemExit as stopped:
            code = stopped.code
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def saved(tmp_path: Path, text: str) -> str:
    path = tmp_path / "input.x12"
    path.write_bytes(text.encode("utf-8"))
    return str(path)


def assert_refused(result: Tuple[Optional[int], str, str]) -> List[str]:
    """Checks the shape of a refusal and returns the problem lines."""
    code, out, err = result
    assert code == 1
    assert out == ""
    assert "Traceback" not in err
    assert NAME not in err
    lines = err.splitlines()
    assert lines[0] == HEADER
    assert len(lines) > 1
    for line in lines[1:]:
        assert line.startswith("  ") and line.strip()
    return lines[1:]


# --- refusals --------------------------------------------------------------


@pytest.mark.parametrize("flags", MODES, ids=MODE_IDS)
@pytest.mark.parametrize("case", list(REFUSED_BY_ALL))
def test_refused_in_every_mode(tmp_path, capsys, case, flags):
    text, said = REFUSED_BY_ALL[case]
    problems = assert_refused(run(capsys, *flags, saved(tmp_path, text)))
    assert len(problems) == 1
    assert said in problems[0]


@pytest.mark.parametrize("flags", MODEL_MODES, ids=MODEL_MODE_IDS)
@pytest.mark.parametrize("case", list(REFUSED_BY_MODEL_MODES))
def test_refused_when_models_are_built(tmp_path, capsys, case, flags):
    text, said = REFUSED_BY_MODEL_MODES[case]
    problems = assert_refused(run(capsys, *flags, saved(tmp_path, text)))
    assert len(problems) == 1
    assert said in problems[0]


@pytest.mark.parametrize("flags", MODEL_MODES, ids=MODEL_MODE_IDS)
def test_each_model_problem_has_its_own_line_and_location(tmp_path, capsys, flags):
    text = edit("BHT*0022*13*", "BHT*9999*ZZ*")
    problems = assert_refused(run(capsys, *flags, saved(tmp_path, text)))
    assert problems == [
        "  header.bht_segment.hierarchical_structure_code: Input should be '0022'",
        "  header.bht_segment.transaction_set_purpose_code: "
        "Input should be '01' or '13'",
    ]


@pytest.mark.parametrize("flags", MODEL_MODES, ids=MODEL_MODE_IDS)
def test_a_problem_without_a_location_has_no_prefix(tmp_path, capsys, flags):
    text = edit("SE*13*", "SE*99*")
    problems = assert_refused(run(capsys, *flags, saved(tmp_path, text)))
    assert problems == ["  SE segment count 99 != actual count 13"]


@pytest.mark.parametrize("flags", MODEL_MODES, ids=MODEL_MODE_IDS)
def test_nothing_is_printed_when_a_later_set_is_refused(tmp_path, capsys, flags):
    path = saved(tmp_path, two_sets_second_invalid())
    problems = assert_refused(run(capsys, *flags, path))
    assert problems == [
        "  header.bht_segment.hierarchical_structure_code: Input should be '0022'"
    ]


@pytest.mark.parametrize("flags", MODES, ids=MODE_IDS)
@pytest.mark.parametrize("kind", ["missing", "directory", "empty_argument"])
def test_a_path_that_is_not_a_readable_file(tmp_path, capsys, kind, flags):
    target = {
        "missing": str(tmp_path / "absent.x12"),
        "directory": str(tmp_path),
        "empty_argument": "",
    }[kind]
    assert_refused(run(capsys, *flags, target))


@pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs file permissions that bind the current user",
)
@pytest.mark.parametrize("flags", MODES, ids=MODE_IDS)
def test_a_file_without_read_permission(tmp_path, capsys, flags):
    path = saved(tmp_path, VALID)
    os.chmod(path, 0)
    try:
        assert_refused(run(capsys, *flags, path))
    finally:
        os.chmod(path, 0o600)


@pytest.mark.parametrize("flags", MODES, ids=MODE_IDS)
@pytest.mark.parametrize("padding", [0, 100_000], ids=["near_start", "far_in"])
def test_bytes_that_are_not_utf8(tmp_path, capsys, padding, flags):
    # far in, the first look at the file succeeds and reading it fails later
    path = tmp_path / "input.x12"
    path.write_bytes(VALID.encode() + b"\n" * padding + b"\xff\xfe")
    assert_refused(run(capsys, *flags, str(path)))


@pytest.mark.parametrize(
    "extra",
    [["-p"], ["-x"], ["-p", "-x"], ["-d"], ["-m", "-d", "-p"], ["-s", "-p"]],
    ids=" ".join,
)
def test_output_options_do_not_change_a_refusal(tmp_path, capsys, extra):
    path = saved(tmp_path, VALID[:60])
    assert_refused(run(capsys, *extra, path))


@pytest.mark.parametrize("flags", MODES, ids=MODE_IDS)
def test_the_process_exits_1_without_a_traceback(tmp_path, flags):
    # what the installed console script does, in a real process
    source = str(Path(x12sdk.__file__).resolve().parents[1])
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from x12sdk.cli import main; sys.exit(main())",
            *flags,
            saved(tmp_path, VALID[:60]),
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": source, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=120,
    )
    assert_refused((done.returncode, done.stdout, done.stderr))


# --- the operating system refuses ------------------------------------------


@pytest.mark.parametrize("flags", MODES, ids=MODE_IDS)
@pytest.mark.parametrize("spelling", ["$X12_TEST_DIR", "~"], ids=["variable", "home"])
def test_a_path_written_with_a_variable_or_tilde(
    tmp_path, capsys, monkeypatch, spelling, flags
):
    # The reader expands the path to see that it is an X12 file, but has
    # opened the unexpanded one, which raises FileNotFoundError. Reading the
    # file would be as good an answer as refusing it: either is accepted, a
    # traceback is not.
    saved(tmp_path, VALID)
    for name in ("X12_TEST_DIR", "HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.chdir(tmp_path)  # holds no directory called "~" or "$..."

    result = run(capsys, *flags, f"{spelling}/input.x12")

    code, out, err = result
    if code in (None, 0):
        assert err == ""
        assert NAME in out
        json.loads(out)
    else:
        assert_refused(result)


class _FailingStream(io.StringIO):
    """Reads the ISA segment, then fails as a disk or network share would."""

    def read(self, size=-1):
        if size is None or size < 0 or size > 106:
            raise OSError(errno.EIO, "Input/output error")
        return super().read(size)


def _denied(*args, **kwargs):
    raise PermissionError(errno.EACCES, "Permission denied")


def _failing(*args, **kwargs):
    return _FailingStream(VALID)


@pytest.mark.parametrize("flags", MODES, ids=MODE_IDS)
@pytest.mark.parametrize(
    "opener,said",
    [(_denied, "Permission denied"), (_failing, "Input/output error")],
    ids=["opening", "reading"],
)
def test_an_os_error_is_reported(tmp_path, capsys, monkeypatch, opener, said, flags):
    path = saved(tmp_path, VALID)
    # only the reader's own open: the check that the path is a file still works
    monkeypatch.setattr("x12sdk.io.open", opener, raising=False)
    problems = assert_refused(run(capsys, *flags, path))
    assert len(problems) == 1
    assert said in problems[0]


# --- a fault in the program is not a bad file ------------------------------


@pytest.mark.parametrize("flags", MODES, ids=MODE_IDS)
@pytest.mark.parametrize("stage", ["opening", "reading"])
@pytest.mark.parametrize("fault", [TypeError, RuntimeError])
def test_a_programming_error_is_not_reported_as_a_bad_file(
    tmp_path, capsys, monkeypatch, fault, stage, flags
):
    path = saved(tmp_path, VALID)

    def broken(*args, **kwargs):
        raise fault("a fault in the program")

    if stage == "opening":
        monkeypatch.setattr(X12SegmentReader, "__enter__", broken)
    elif "-s" in flags:
        monkeypatch.setattr(X12SegmentReader, "segments", broken)
    else:
        monkeypatch.setattr(X12ModelReader, "models", broken)

    with pytest.raises(fault, match="a fault in the program"):
        run(capsys, *flags, path)
    captured = capsys.readouterr()
    assert captured.out == ""
    assert HEADER not in captured.err


# --- unchanged behaviour ---------------------------------------------------


def expected_models(path: str, exclude: bool, delimiters: bool) -> List:
    with X12ModelReader(path, output_delimiters=delimiters) as reader:
        return [
            m.model_dump(exclude_unset=True, exclude_none=exclude)
            for m in reader.models()
        ]


@pytest.mark.parametrize(
    "flags",
    [[], ["-m"], ["-p"], ["-x"], ["-d"], ["-m", "-p", "-x", "-d"]],
    ids=lambda flags: " ".join(flags) or "default",
)
def test_a_valid_file_prints_its_models(tmp_path, capsys, flags):
    path = saved(tmp_path, VALID)
    code, out, err = run(capsys, *flags, path)
    models = expected_models(path, "-x" in flags, "-d" in flags)
    indent = 4 if "-p" in flags else None
    assert code in (None, 0)
    assert err == ""
    assert out == json.dumps(models, cls=X12JsonEncoder, indent=indent) + "\n"
    assert len(json.loads(out)) == 1


@pytest.mark.parametrize("flags", [["-s"], ["-s", "-p"]], ids=" ".join)
def test_a_valid_file_prints_its_segments(tmp_path, capsys, flags):
    code, out, err = run(capsys, *flags, saved(tmp_path, VALID))
    assert code in (None, 0)
    assert err == ""
    rows = json.loads(out)
    assert len(rows) == 17
    assert rows[3] == {
        "BHT00": "BHT",
        "BHT01": "0022",
        "BHT02": "13",
        "BHT03": "10001234",
        "BHT04": "20060501",
        "BHT05": "1319",
    }
    indent = 4 if "-p" in flags else None
    assert out == json.dumps(rows, indent=indent) + "\n"


@pytest.mark.parametrize("case", list(REFUSED_BY_MODEL_MODES))
def test_segment_mode_still_reads_what_only_models_refuse(tmp_path, capsys, case):
    text, _ = REFUSED_BY_MODEL_MODES[case]
    code, out, err = run(capsys, "-s", saved(tmp_path, text))
    assert code in (None, 0)
    assert err == ""
    assert json.loads(out)[0]["ISA00"] == "ISA"


@pytest.mark.parametrize(
    "old,new",
    [("BHT*0022*13*", "BHT*9999*ZZ*"), ("SE*13*", "SE*99*")],
    ids=["model_values", "segment_count"],
)
def test_segment_mode_does_not_validate(tmp_path, capsys, old, new):
    code, out, err = run(capsys, "-s", saved(tmp_path, edit(old, new)))
    assert code in (None, 0)
    assert err == ""
    assert len(json.loads(out)) == 17


@pytest.mark.parametrize(
    "argv,said",
    [
        ([], "the following arguments are required: file"),
        (["-s", "-m", "absent.x12"], "not allowed with argument"),
        (["-s", "-d", "absent.x12"], "-s (segment mode) does not support -d"),
        (["--no-such-option", "absent.x12"], "unrecognized arguments"),
    ],
    ids=["no_file", "both_modes", "delimiters_in_segment_mode", "unknown_option"],
)
def test_usage_errors_are_as_before(capsys, argv, said):
    code, out, err = run(capsys, *argv)
    assert code == 2
    assert out == ""
    assert err.startswith("usage: x12sdk")
    assert said in err
    assert HEADER not in err


def test_help_is_as_before(capsys):
    code, out, err = run(capsys, "--help")
    assert code == 0
    assert out.startswith("usage: x12sdk")
    assert err == ""
