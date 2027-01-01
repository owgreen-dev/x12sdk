"""
``x12sdk`` and ``x12sdk-table`` on an argument that names no X12 file, and
``x12sdk-table -o`` on an output file that cannot be written.

Pinned here:
- a path that does not exist, a directory, and a file that is not X12 (an empty
  one included) are each reported as what they are, with the path as typed, under
  the usual header, never as a fault in the argument's Python type;
- the exit status stays 1 for ``x12sdk`` and 2 for ``x12sdk-table``;
- strict ``x12sdk-table`` gives the "--lenient" hint for those three, as it does
  for an X12 file that is refused; under --lenient they carry no hint;
- an output file that cannot be written is reported with exit status 1, never a
  traceback, and no "rows written" line;
- X12 text as the argument, good files and writable outputs work as before;
- a "~" path is read as the file it names, and when that file is recognised as
  X12 but then cannot be opened, the system's error is reported with exit
  status 1 and no "--lenient" hint;
- an X12 document read through /dev/stdin, a FIFO and /dev/null are reported as
  before;
- an argument that is evidently X12 content rather than a path is never echoed;
- a file that cannot be reached or read is "cannot open" with the system's reason,
  and an ISA file that does not decode "cannot be read as text:".

Every input is invented, or a copy of a sample under resources/, in a temporary
directory.
"""

import errno
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import pytest

import x12sdk
from x12sdk import cli, tables

SAMPLE = (
    Path(__file__).parent
    / "resources"
    / "835_005010X221A1"
    / ("cob-contractural-adjustment.835")
)

HEADERS = {
    "x12sdk": "x12sdk: the file could not be read:",
    "x12sdk-table": "x12sdk-table: the file could not be read:",
}
STATUS = {"x12sdk": 1, "x12sdk-table": 2}
OUTPUT_HEADER = "x12sdk-table: the output file could not be written:"
HINT_LINE = "  (--lenient writes the valid claims anyway)"

COMMANDS = [
    ("x12sdk", []),
    ("x12sdk", ["-m"]),
    ("x12sdk", ["-s"]),
    ("x12sdk-table", []),
    ("x12sdk-table", ["--lenient"]),
]
COMMAND_IDS = ["x12sdk", "x12sdk-m", "x12sdk-s", "table", "table-lenient"]
TABLE_FLAGS = [[], ["--lenient"]]
TABLE_FLAG_IDS = ["strict", "lenient"]

# what each kind of argument must be called, in any letter case
SAID = {
    "missing": "no such file",
    "directory": "is a directory",
    "not_x12": "not an x12 file",
}

# (kind, the argument as typed); "./" shows that the path is not rewritten
TARGETS = {
    "missing": ("missing", "absent.x12"),
    "missing_dotted": ("missing", "./nowhere/absent.x12"),
    "directory": ("directory", "./claims_in"),
    "text_file": ("not_x12", "./notes.txt"),
    "empty_file": ("not_x12", "./blank.x12"),
    "binary_file": ("not_x12", "./image.bin"),
}


@pytest.fixture
def work(tmp_path, monkeypatch):
    """The current directory, holding one of each kind of target."""
    (tmp_path / "claims_in").mkdir()
    (tmp_path / "notes.txt").write_text("hello\n")
    (tmp_path / "blank.x12").write_bytes(b"")
    (tmp_path / "image.bin").write_bytes(b"\xff\xfe\x00\x01")
    (tmp_path / "good.835").write_bytes(SAMPLE.read_bytes())
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.chdir(tmp_path)  # holds no directory called "~"
    return tmp_path


def run(capsys, command: str, *argv: str) -> Tuple[Optional[int], str, str]:
    """main() as the console script runs it: (exit status, stdout, stderr)."""
    try:
        if command == "x12sdk":
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(sys, "argv", ["x12sdk", *argv])
                code = cli.main()
        else:
            code = tables.main(list(argv))
    except OSError as error:
        pytest.fail(f"main() let an OS error escape as a traceback: {error!r}")
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def in_process(cwd: Path, command: str, *argv: str, env=None, **options):
    """The installed console script, in a real process."""
    module = "x12sdk.cli" if command == "x12sdk" else "x12sdk.tables"
    source = str(Path(x12sdk.__file__).resolve().parents[1])
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            f"import sys; from {module} import main; sys.exit(main())",
            *argv,
        ],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env={
            **os.environ,
            "PYTHONPATH": source,
            "PYTHONDONTWRITEBYTECODE": "1",
            **(env or {}),
        },
        **{"timeout": 120, **options},
    )
    return done.returncode, done.stdout, done.stderr


def problem_lines(err: str, header: str) -> List[str]:
    """The lines under the header, each indented two spaces."""
    lines = err.splitlines()
    assert lines[0] == header
    assert len(lines) > 1
    for line in lines[1:]:
        assert line.startswith("  ") and line.strip()
    return lines[1:]


def without_hint(err: str, header: str) -> List[str]:
    """The problem lines other than the hint: there must be at least one."""
    lines = [line for line in problem_lines(err, header) if line != HINT_LINE]
    assert lines, err
    return lines


def assert_named(result, command: str, kind: str, typed: str) -> None:
    code, out, err = result
    assert code == STATUS[command]
    assert out == ""
    assert "Invalid x12_input" not in err
    assert "<class" not in err
    assert "Traceback" not in err
    lines = without_hint(err, HEADERS[command])
    assert any(typed in line for line in lines), lines
    # the path is taken out first, so that its own words cannot count
    words = "\n".join(line.replace(typed, " ") for line in lines).lower()
    for other, said in SAID.items():
        if other == kind:
            assert said in words
        else:
            assert said not in words


# --- what the argument is --------------------------------------------------


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
@pytest.mark.parametrize("target", list(TARGETS))
def test_the_report_says_what_the_argument_is(work, capsys, command, flags, target):
    kind, typed = TARGETS[target]
    assert_named(run(capsys, command, *flags, typed), command, kind, typed)


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
def test_a_missing_tilde_path_is_shown_as_typed(work, capsys, command, flags):
    typed = "~/absent.x12"
    assert_named(run(capsys, command, *flags, typed), command, "missing", typed)


@pytest.mark.parametrize("command", list(HEADERS))
@pytest.mark.parametrize("target", ["missing", "directory", "text_file"])
def test_the_process_says_what_the_argument_is(work, command, target):
    kind, typed = TARGETS[target]
    assert_named(in_process(work, command, typed), command, kind, typed)


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
@pytest.mark.parametrize("target", list(TARGETS))
def test_the_exit_status_and_shape_are_as_before(work, capsys, command, flags, target):
    code, out, err = run(capsys, command, *flags, TARGETS[target][1])
    assert code == STATUS[command]
    assert out == ""
    without_hint(err, HEADERS[command])


# --- the --lenient hint ----------------------------------------------------


@pytest.mark.parametrize("flags", TABLE_FLAGS, ids=TABLE_FLAG_IDS)
@pytest.mark.parametrize("target", list(TARGETS))
def test_only_strict_mode_hints_when_there_is_no_x12_file(work, capsys, flags, target):
    code, out, err = run(capsys, "x12sdk-table", *flags, TARGETS[target][1])
    lines = err.splitlines()
    assert lines[0] == HEADERS["x12sdk-table"]
    hints = [line for line in lines if line.lstrip().startswith("(--lenient")]
    assert hints == ([] if flags else [HINT_LINE])


@pytest.mark.parametrize("case", ["segment_count", "cut_isa"])
def test_a_refused_x12_file_keeps_the_lenient_hint(work, capsys, case):
    text = SAMPLE.read_text()
    if case == "segment_count":
        assert "SE*" in text
        text = text.replace("SE*", "SE*9", 1)
    else:
        text = text[:60]
    (work / "refused.835").write_text(text)

    code, out, err = run(capsys, "x12sdk-table", "refused.835")

    assert code == 2
    assert out == ""
    assert HINT_LINE in problem_lines(err, HEADERS["x12sdk-table"])


# --- the output file -------------------------------------------------------


def os_reason(path: str) -> str:
    """What this operating system says about writing to ``path``."""
    try:
        with open(path, "w"):
            pass
    except OSError as error:
        return error.strerror
    raise AssertionError(f"{path} can be written")


def assert_output_refused(result, typed: str, reason: str) -> None:
    code, out, err = result
    assert code == 1
    assert out == ""
    assert "Traceback" not in err
    lines = problem_lines(err, OUTPUT_HEADER)
    assert any(typed in line and reason in line for line in lines), lines
    assert not any(re.match(r"\d+ rows written to ", line) for line in err.splitlines())


@pytest.mark.parametrize("flags", TABLE_FLAGS, ids=TABLE_FLAG_IDS)
@pytest.mark.parametrize(
    "out_path",
    ["./nowhere/rows.csv", "./claims_in"],
    ids=["no_parent_directory", "is_a_directory"],
)
def test_an_output_that_cannot_be_written(work, capsys, out_path, flags):
    reason = os_reason(out_path)
    result = run(capsys, "x12sdk-table", *flags, "good.835", "-o", out_path)
    assert_output_refused(result, out_path, reason)
    assert not (work / "nowhere").exists()


def test_the_process_exits_1_without_a_traceback_for_a_bad_output(work):
    out_path = "./nowhere/rows.csv"
    reason = os_reason(out_path)
    result = in_process(work, "x12sdk-table", "good.835", "-o", out_path)
    assert_output_refused(result, out_path, reason)


# --- controls: as before ---------------------------------------------------


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
@pytest.mark.parametrize("lead", ["", "\n  "], ids=["at_start", "after_space"])
def test_x12_text_as_the_argument_still_works(work, capsys, command, flags, lead):
    from_file = run(capsys, command, *flags, "good.835")
    from_text = run(capsys, command, *flags, lead + SAMPLE.read_text())
    assert from_text == from_file
    assert from_text[0] == 0


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
def test_a_good_file_still_converts(work, capsys, command, flags):
    code, out, err = run(capsys, command, *flags, "./good.835")
    assert code == 0
    assert err == ""
    if command == "x12sdk":
        assert json.loads(out)
    else:
        assert out.startswith("transaction_set,")
        assert len(out.splitlines()) > 1


@pytest.mark.parametrize("flags", TABLE_FLAGS, ids=TABLE_FLAG_IDS)
def test_a_writable_output_still_works(work, capsys, flags):
    _, expected, _ = run(capsys, "x12sdk-table", "good.835")

    code, out, err = run(capsys, "x12sdk-table", *flags, "good.835", "-o", "./rows.csv")

    assert code == 0
    assert out == ""
    assert err == f"{len(expected.splitlines()) - 1} rows written to ./rows.csv\n"
    assert (work / "rows.csv").read_text() == expected


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
def test_an_existing_tilde_path_is_read(work, capsys, command, flags):
    plain = run(capsys, command, *flags, "good.835")
    assert plain[0] == 0
    assert run(capsys, command, *flags, "~/good.835") == plain


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
def test_a_tilde_path_that_cannot_be_opened(work, capsys, monkeypatch, command, flags):
    raised = []

    def refuse(file, *args, **kwargs):
        raised.append(OSError(errno.EACCES, os.strerror(errno.EACCES), file))
        raise raised[-1]

    # only the reader's open: the file has already been recognised as X12
    monkeypatch.setattr("x12sdk.io.open", refuse, raising=False)
    code, out, err = run(capsys, command, *flags, "~/good.835")
    assert code == 1
    assert out == ""
    assert len(raised) == 1
    assert problem_lines(err, HEADERS[command]) == [f"  {raised[0]}"]


# --- a document read through /dev/stdin ------------------------------------


def stdin_document(case: str) -> str:
    text = SAMPLE.read_text()
    old, new = {
        "good": ("SE*", "SE*"),
        "segment_count": ("SE*", "SE*9"),
        "group_count": ("GE*", "GE*9"),
    }[case]
    assert old in text
    return text.replace(old, new, 1)


@pytest.mark.skipif(not os.path.exists("/dev/stdin"), reason="no /dev/stdin")
@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
@pytest.mark.parametrize("case", ["good", "segment_count", "group_count"])
def test_a_document_on_stdin_is_reported_as_the_file_is(work, command, flags, case):
    (work / "piped.835").write_text(stdin_document(case))
    from_file = in_process(work, command, *flags, "piped.835")
    with open(work / "piped.835", "rb") as document:
        from_stdin = in_process(work, command, *flags, "/dev/stdin", stdin=document)
    assert "not an x12 file" not in from_stdin[2].lower()
    assert from_stdin == from_file


# --- content given as the argument is not echoed ---------------------------

MARKER = "ZZMARKERZZ"
ELEMENTS = f"NM1*QC*1*{MARKER}*PAT****MI*000000000~"
CONTENT = {
    "bom": "\ufeff" + SAMPLE.read_text().replace("NM1*", f"NM1*{MARKER}*", 1),
    "no_leading_isa": f"GS*HP*A*B~\n{ELEMENTS}\n",
    "star_on_one_line": ELEMENTS,
    "newline_only": f"{MARKER}|one~\n{MARKER}|two~",
    "carriage_return_only": f"{MARKER}|one~\r{MARKER}|two~",
    "over_1024_characters": (MARKER + "|") * 100,
}


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
@pytest.mark.parametrize("case", list(CONTENT))
def test_content_given_as_the_argument_is_not_echoed(
    work, capsys, command, flags, case
):
    argument = CONTENT[case]
    assert MARKER in argument
    if case == "over_1024_characters":
        assert len(argument) > 1024 and not set("*\r\n") & set(argument)

    code, out, err = run(capsys, command, *flags, argument)

    assert code == STATUS[command]
    assert out == ""
    assert MARKER not in err
    assert "Traceback" not in err
    without_hint(err, HEADERS[command])


# --- a file that cannot be reached or read ---------------------------------


@pytest.fixture(params=["closed_directory", "no_read_permission", "symlink_loop"])
def unreachable(request, work):
    """(the argument as typed, the operating system's reason for it)"""
    if not hasattr(os, "geteuid") or os.geteuid() == 0:
        pytest.skip("needs file permissions that bind the current user")
    locked = None
    if request.param == "symlink_loop":
        typed = "./loop.835"
        os.symlink("loop.835", work / "loop.835")
    else:
        (work / "locked").mkdir()
        (work / "locked" / "in.835").write_bytes(SAMPLE.read_bytes())
        typed = "./locked/in.835"
        locked = work / "locked"
        if request.param == "no_read_permission":
            locked = locked / "in.835"
    mode = locked.stat().st_mode if locked else None
    if locked:
        os.chmod(locked, 0)
    try:
        try:
            with open(typed, "rb"):
                pass
        except OSError as error:
            reason = error.strerror
        else:
            raise AssertionError(f"{typed} can be read")
        yield typed, reason
    finally:
        if locked:
            os.chmod(locked, mode)


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
def test_a_file_that_cannot_be_opened(unreachable, capsys, command, flags):
    typed, reason = unreachable

    code, out, err = run(capsys, command, *flags, typed)

    assert code == STATUS[command]
    assert out == ""
    assert "Invalid x12_input" not in err
    lines = without_hint(err, HEADERS[command])
    assert any(
        "cannot open" in line and typed in line and reason in line for line in lines
    ), lines
    words = "\n".join(line.replace(typed, " ") for line in lines).lower()
    assert SAID["missing"] + ":" not in words
    assert SAID["not_x12"] not in words
    if reason.lower() != "no such file or directory":
        assert SAID["missing"] not in words


# --- an ISA file that does not decode --------------------------------------


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
def test_an_isa_file_that_is_not_text(work, command, flags):
    content = bytearray(SAMPLE.read_bytes())
    assert content.startswith(b"ISA")
    content[10] = 0xE9
    (work / "accented.835").write_bytes(bytes(content))
    typed = "./accented.835"

    # UTF-8 mode: a locale that decodes every byte would not show this
    code, out, err = in_process(work, command, *flags, typed, env={"PYTHONUTF8": "1"})

    assert code == STATUS[command]
    assert out == ""
    assert "Invalid x12_input" not in err
    assert "not an x12 file" not in err.lower()
    assert "Traceback" not in err
    lines = without_hint(err, HEADERS[command])
    assert any(f"cannot be read as text: {typed}" in line for line in lines), lines


# --- not a regular file: as before -----------------------------------------


@pytest.mark.parametrize("command,flags", COMMANDS, ids=COMMAND_IDS)
@pytest.mark.parametrize("kind", ["fifo", "null_device"])
def test_a_fifo_or_device_is_reported_as_before(work, command, flags, kind):
    if kind == "fifo":
        if not hasattr(os, "mkfifo"):
            pytest.skip("no FIFOs")
        os.mkfifo(work / "pipe.835")
        typed = "./pipe.835"
    else:
        typed = "/dev/null"
        if not os.path.exists(typed):
            pytest.skip("no /dev/null")

    # nothing writes to the FIFO: opening it would run into the timeout
    code, out, err = in_process(work, command, *flags, typed, timeout=30)

    assert code == STATUS[command]
    assert out == ""
    assert without_hint(err, HEADERS[command]) == [
        "  Invalid x12_input <class 'str'>. Expecting string or file path"
    ]
