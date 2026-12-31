"""
``check`` and ``x12sdk-validate`` on a file that exists but that the system
refuses to open or read.

Pinned here:
- such a file is an ordinary INVALID result with one problem, "cannot be opened
  or read: <the system's reason>", whatever it holds and however its path is
  typed, in text and in JSON, with exit status 1, and every other file is still
  checked; a file in a directory that cannot be entered is one too;
- a readable file that is not X12 is "not an X12 file" and a missing one is
  "file not found", also when the path is typed with "~" or "$HOME", or the
  file's own name holds a "$";
- text too long to be a file name is never "cannot be opened";
- a directory, and text that is not a path, are reported as before, also where
  the system refuses the text as a name, and a null byte or a lone surrogate in
  a path never raises;
- with ``allow_paths=False`` nothing tells an unreadable file from a missing one;
- a FIFO is never opened, since that could block for ever.

Every input is generated, or invented, in a temporary directory.
"""

import builtins
import errno
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import x12sdk
from x12sdk import validation
from x12sdk.generate import generate_835
from x12sdk.validation import CheckResult, Problem, check

NOT_X12 = "not an X12 file: X12 begins with an ISA segment"
NOT_FOUND = "file not found"
DENIED = f"cannot be opened or read: {os.strerror(errno.EACCES)}"

CONTENTS = {
    "x12": generate_835(seed=4, claims=1).encode(),
    "text": b"hello\n",
    "not_utf8": b"\xff\xfe\x80\x81",
    "empty": b"",
}

# the ways to type the path of a file in the home directory
TYPED = ["~/locked.835", "$HOME/locked.835", "../home/locked.835"]


def invalid(message: str) -> CheckResult:
    """The whole result for a file with this one problem."""
    return CheckResult(
        valid=False,
        transactions=[],
        problems=[Problem(location="", where="file", message=message)],
    )


@pytest.fixture
def work(tmp_path, monkeypatch):
    """The current directory, beside a separate home directory."""
    home = tmp_path / "home"
    here = tmp_path / "here"
    home.mkdir()
    here.mkdir()
    (here / "first.835").write_text(generate_835(seed=2, claims=1))
    (here / "last.835").write_text(generate_835(seed=3, claims=2))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(here)
    return here


@pytest.fixture
def lock(work):
    """Makes a file in the home directory that this user may not open."""
    locked = []

    def make(content: bytes = CONTENTS["x12"], path=None) -> Path:
        path = path or work.parent / "home" / "locked.835"
        path.write_bytes(content)
        path.chmod(0)
        locked.append(path)
        try:
            path.open("rb").close()
        except PermissionError:
            return path
        pytest.skip("needs file permissions that bind the current user")

    yield make
    for path in locked:
        path.chmod(0o600)


def in_process(*argv: str, timeout: int = 120):
    """``x12sdk-validate`` in a real process: (exit status, stdout, stderr)."""
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from x12sdk.validation import main; sys.exit(main())",
            *argv,
        ],
        capture_output=True,
        encoding="utf-8",
        env={
            **os.environ,
            "PYTHONPATH": str(Path(x12sdk.__file__).resolve().parents[1]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
        },
        timeout=timeout,
    )
    return done.returncode, done.stdout, done.stderr


# --- a file the system refuses to open or read -----------------------------


@pytest.mark.parametrize("content", list(CONTENTS.values()), ids=list(CONTENTS))
def test_an_unreadable_file_is_reported_whatever_it_holds(lock, content):
    assert check(str(lock(content))) == invalid(DENIED)


@pytest.mark.parametrize("typed", TYPED)
def test_an_unreadable_file_is_reported_however_it_is_typed(lock, typed):
    lock()
    assert check(typed) == invalid(DENIED)


def test_an_unreadable_file_whose_name_holds_a_variable(lock, work, monkeypatch):
    monkeypatch.setenv("U", "zz")
    lock(CONTENTS["text"], work / "note$U.txt")
    assert check("note$U.txt") == invalid(DENIED)


@pytest.mark.parametrize("start", ["../home", "~", "$HOME"])
def test_a_file_in_a_directory_that_cannot_be_entered(work, start):
    closed = work.parent / "home" / "closed"
    closed.mkdir()
    (closed / "in.835").write_bytes(CONTENTS["x12"])
    closed.chmod(0)
    try:
        try:
            os.stat(closed / "in.835")
        except PermissionError:
            pass
        else:
            pytest.skip("needs file permissions that bind the current user")
        assert check(f"{start}/closed/in.835") == invalid(DENIED)
    finally:
        closed.chmod(0o700)


def patch_opens(monkeypatch, path: Path, replacement) -> None:
    """
    Has every way of opening this one file call ``replacement`` instead, so
    the test does not depend on where, or how, the library opens it.
    """

    def patched(original):
        def opens(file, *args, **kwargs):
            try:
                chosen = os.path.samefile(file, path)
            except (OSError, TypeError, ValueError):
                chosen = False
            return (replacement if chosen else original)(file, *args, **kwargs)

        return opens

    for module in (builtins, io, os):
        monkeypatch.setattr(module, "open", patched(module.open))


@pytest.mark.parametrize("content", list(CONTENTS.values()), ids=list(CONTENTS))
@pytest.mark.parametrize(
    "code",
    [errno.EIO, errno.EMFILE, errno.EINVAL],
    ids=["EIO", "EMFILE", "EINVAL"],
)
def test_the_reason_is_the_one_the_open_gave(work, monkeypatch, code, content):
    path = work / "refused.835"
    path.write_bytes(content)

    def refuse(file, *args, **kwargs):
        raise OSError(code, os.strerror(code), file)

    patch_opens(monkeypatch, path, refuse)
    expected = invalid(f"cannot be opened or read: {os.strerror(code)}")
    assert check("refused.835") == expected
    assert check("first.835").valid


def test_a_file_that_opens_but_cannot_be_read(work, monkeypatch):
    path = work / "refused.835"
    path.write_bytes(CONTENTS["x12"])

    class FailingFile(io.FileIO):
        def _fail(self, *args):
            raise OSError(errno.EIO, os.strerror(errno.EIO))

        read = readall = readinto = _fail

    def open_failing(file, mode="r", *args, **kwargs):
        if not isinstance(mode, str):  # os.open, whose reads are not covered
            pytest.fail("this test needs the file opened with open()")
        raw = io.BufferedReader(FailingFile(file))
        return raw if "b" in mode else io.TextIOWrapper(raw, encoding="utf-8")

    patch_opens(monkeypatch, path, open_failing)
    expected = invalid(f"cannot be opened or read: {os.strerror(errno.EIO)}")
    assert check("refused.835") == expected


@pytest.mark.parametrize("typed", TYPED)
def test_the_command_reports_it_and_checks_the_other_files(lock, capsys, typed):
    lock()
    assert validation.main(["first.835", typed, "last.835"]) == 1

    captured = capsys.readouterr()
    assert captured.err == ""
    lines = captured.out.splitlines()
    assert lines[0].startswith("first.835: valid")
    assert lines[1:-1] == [f"{typed}: INVALID", f"  file: {DENIED}"]
    assert lines[-1].startswith("last.835: valid")


@pytest.mark.parametrize("typed", TYPED)
def test_json_mode_reports_it_and_checks_the_other_files(lock, capsys, typed):
    lock()
    assert validation.main(["--json", "first.835", typed, "last.835"]) == 1

    captured = capsys.readouterr()
    assert captured.err == ""
    first, refused, last = map(json.loads, captured.out.splitlines())
    assert refused == {
        "file": typed,
        "valid": False,
        "transactions": [],
        "problems": [{"location": "", "where": "file", "message": DENIED}],
    }
    assert (first["file"], first["valid"]) == ("first.835", True)
    assert (last["file"], last["valid"]) == ("last.835", True)


def test_the_process_reports_it_and_checks_the_other_files(lock):
    path = str(lock())
    code, out, err = in_process(path, "last.835")
    assert (code, err) == (1, "")
    lines = out.splitlines()
    assert lines[:2] == [f"{path}: INVALID", f"  file: {DENIED}"]
    assert lines[2].startswith("last.835: valid")


# --- every other source ----------------------------------------------------


@pytest.mark.parametrize("name", ["text", "not_utf8", "empty"])
def test_a_readable_file_that_is_not_x12(work, name):
    (work / "notes.txt").write_bytes(CONTENTS[name])
    assert check("notes.txt") == invalid(NOT_X12)


@pytest.mark.parametrize("typed", ["~/notes.txt", "$HOME/notes.txt"])
def test_a_readable_file_that_is_not_x12_in_the_home_directory(work, typed):
    (work.parent / "home" / "notes.txt").write_bytes(CONTENTS["text"])
    assert check(typed) == invalid(NOT_X12)


@pytest.mark.parametrize("typed", ["absent.835", "~/absent.835", "$HOME/absent.835"])
def test_a_missing_file(work, typed):
    assert check(typed) == invalid(NOT_FOUND)


def test_a_missing_file_when_the_home_path_holds_a_tilde(work, monkeypatch):
    home = work.parent / "ho~me"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    assert check("~/absent.835") == invalid(NOT_FOUND)


def test_a_path_through_a_regular_file(work):
    (work / "notes.txt").write_bytes(CONTENTS["text"])
    assert check("notes.txt/a.835") == invalid(NOT_FOUND)


def test_a_readable_file_whose_name_holds_a_variable(work, monkeypatch):
    monkeypatch.setenv("U", "zz")
    (work / "note$U.txt").write_bytes(CONTENTS["text"])
    assert check("note$U.txt") == invalid(NOT_X12)


@pytest.mark.parametrize("length", [300, 1500, 4000])
@pytest.mark.parametrize("unit,message", [("HL*1~", NOT_X12), ("x", NOT_FOUND)])
def test_text_longer_than_a_file_name(work, unit, message, length):
    assert check(unit * (length // len(unit))) == invalid(message)


@pytest.mark.parametrize("text", ["HL*1~", "HL*1~NM1*85~", "~", "~HL*1~"])
def test_text_with_a_segment_terminator_is_not_a_missing_file(work, text):
    assert check(text) == invalid(NOT_X12)


@pytest.mark.parametrize(
    "source",
    [
        "a\0b.835",
        "~/a\0b.835",
        "~a\0b/c.835",
        "~a\0b" + "x" * 5000,
        "$HOME/a\0b.835",
        "HL*1\0~",
        "\0",
    ],
    ids=["name", "home", "user", "long_user", "variable", "text", "only"],
)
def test_a_null_byte_never_raises(work, source):
    result = check(source)
    assert result.valid is False
    assert result.transactions == []
    assert [problem.where for problem in result.problems] == ["file"]


@pytest.mark.parametrize(
    "source,message",
    [
        ("a\ud800b", NOT_FOUND),
        ("~/\ud800", NOT_FOUND),
        ("HL*1*\ud800~", NOT_X12),
    ],
    ids=["name", "home", "text"],
)
def test_a_lone_surrogate_never_raises(work, source, message):
    assert check(source) == invalid(message)


@pytest.mark.parametrize(
    "source,message",
    [("HL*1~NM1*85~", NOT_X12), ("a*b.835", NOT_FOUND)],
    ids=["text", "name"],
)
def test_a_name_the_system_does_not_allow(work, monkeypatch, source, message):
    # some systems refuse such a name as invalid instead of not finding it
    real_stat = os.stat
    refused = []

    def stat(path, *args, **kwargs):
        if isinstance(path, (str, os.PathLike)) and "*" in str(path):
            refused.append(path)
            raise OSError(errno.EINVAL, os.strerror(errno.EINVAL), path)
        return real_stat(path, *args, **kwargs)

    monkeypatch.setattr(os, "stat", stat)
    result = check(source)
    monkeypatch.undo()
    assert result == invalid(message)
    assert refused  # the name did reach the system


@pytest.mark.parametrize("mode", [0o700, 0], ids=["open", "closed"])
def test_a_directory(work, mode):
    directory = work / "directory"
    directory.mkdir()
    directory.chmod(mode)
    try:
        assert check("directory") == invalid(NOT_X12)
    finally:
        directory.chmod(0o700)


def test_an_unreadable_file_is_not_revealed_when_paths_are_not_allowed(lock):
    path = lock()
    refused = [check(typed, allow_paths=False) for typed in [str(path), *TYPED]]
    missing = check(str(path.with_name("absent.835")), allow_paths=False)
    assert missing.valid is False
    assert all(result == missing for result in refused)


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
def test_a_fifo_is_never_opened(work):
    os.mkfifo(work / "pipe")
    # nothing writes to the FIFO, so opening it would block until the timeout
    code, out, err = in_process("pipe", "last.835", timeout=60)
    assert (code, err) == (1, "")
    lines = out.splitlines()
    assert lines[:2] == ["pipe: INVALID", f"  file: {NOT_X12}"]
    assert lines[2].startswith("last.835: valid")
