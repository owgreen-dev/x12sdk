"""
``x12sdk-validate`` on a path it accepts but cannot open, and
``x12sdk-generate -o`` on an output file that cannot be written.

Pinned here:
- a file recognised as X12 that the system then refuses to open, typed with "~"
  or "$HOME", and a "~" path for an unknown user are each an ordinary INVALID
  result, in text and in JSON, with exit status 1, and every other file is
  still checked;
- an open that fails is reported with the system's reason;
- with ``allow_paths=False`` nothing tells an existing path from a missing one;
- an error that is not about the input still propagates from ``check``;
- an output file that cannot be written is reported on standard error with exit
  status 1, never a traceback;
- good, missing and non-X12 files, and writable outputs, work as before.

Every input is generated, or invented, in a temporary directory.
"""

import errno
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import x12sdk
from x12sdk import validation
from x12sdk.generate import cli, generate_835
from x12sdk.validation import check

DENIED = os.strerror(errno.EACCES)
UNKNOWN_USER = "~nosuchuser_x12sdk/a.835"
OUTPUT_HEADER = "x12sdk-generate: the output file could not be written:"

# the argument as typed -> the system's reason, where the open is what fails:
# the fixture "refused" has the reader's open of a.835 fail
UNOPENABLE = {
    "~/a.835": DENIED,
    "$HOME/a.835": DENIED,
    UNKNOWN_USER: None,
}

# Run before main() in a real process. No file is certain to open for the check
# that it is X12 and then not for the reader, so the reader's open is replaced.
REFUSE_A835 = """
import errno, os, x12sdk.io
def refuse(file, *args, **kwargs):
    if os.path.basename(file) == "a.835":
        raise OSError(errno.EACCES, os.strerror(errno.EACCES), file)
    return open(file, *args, **kwargs)
x12sdk.io.open = refuse
"""

needs_permissions = pytest.mark.skipif(
    not hasattr(os, "geteuid") or os.geteuid() == 0,
    reason="needs file permissions that bind the current user",
)


@pytest.fixture
def work(tmp_path, monkeypatch):
    """The current directory, and a separate home directory holding a.835."""
    home = tmp_path / "home"
    here = tmp_path / "here"
    home.mkdir()
    here.mkdir()
    (home / "a.835").write_text(generate_835(seed=1, claims=1))
    (here / "first.835").write_text(generate_835(seed=2, claims=1))
    (here / "last.835").write_text(generate_835(seed=3, claims=2))
    (here / "notes.txt").write_text("hello\n")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(here)
    return here


@pytest.fixture
def locked(work):
    """A directory with no permissions, holding a good file."""
    directory = work / "locked"
    directory.mkdir()
    (directory / "in.835").write_text(generate_835(seed=4, claims=1))
    directory.chmod(0)
    yield directory
    directory.chmod(0o700)


@pytest.fixture
def refused(work, monkeypatch):
    """a.835 is recognised as X12, and then the reader cannot open it."""

    def refuse(file, *args, **kwargs):
        if os.path.basename(file) == "a.835":
            raise OSError(errno.EACCES, DENIED, file)
        return open(file, *args, **kwargs)

    monkeypatch.setattr("x12sdk.io.open", refuse, raising=False)
    return work


def in_process(module: str, *argv: str, before: str = ""):
    """
    The console script in a real process: (exit status, stdout, stderr).
    ``before`` is code to run ahead of it.
    """
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            f"{before}\nimport sys; from {module} import main; sys.exit(main())",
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
        timeout=120,
    )
    return done.returncode, done.stdout, done.stderr


def assert_invalid(result, reason=None) -> None:
    assert result.valid is False
    assert result.transactions == []
    assert result.problems
    assert all(problem.message.strip() for problem in result.problems)
    if reason is not None:
        text = " ".join(problem.message for problem in result.problems)
        assert "cannot be opened" in text.lower()
        assert reason in text


# --- x12sdk-validate: a path that cannot be opened -------------------------


@pytest.mark.parametrize("typed", list(UNOPENABLE))
def test_check_returns_a_result_for_a_path_it_cannot_open(refused, typed):
    assert_invalid(check(typed), UNOPENABLE[typed])


@pytest.mark.parametrize("code", [errno.EACCES, errno.EIO, errno.EMFILE])
def test_check_gives_the_reason_the_open_failed(work, monkeypatch, code):
    def refuse(file, *args, **kwargs):
        raise OSError(code, os.strerror(code), file)

    # only the reader's open: the file has already been recognised as X12
    monkeypatch.setattr("x12sdk.io.open", refuse, raising=False)
    assert_invalid(check("first.835"), os.strerror(code))


@needs_permissions
def test_check_returns_a_result_for_a_file_in_a_closed_directory(locked):
    # before Python 3.14, Path.exists() raises PermissionError here
    assert_invalid(check(str(locked / "in.835")))


@pytest.mark.parametrize("typed", list(UNOPENABLE))
def test_the_other_files_are_still_reported(refused, capsys, typed):
    assert validation.main(["first.835", typed, "last.835"]) == 1

    captured = capsys.readouterr()
    assert captured.err == ""
    lines = captured.out.splitlines()
    assert lines[0].startswith("first.835: valid")
    assert lines[1] == f"{typed}: INVALID"
    problems = lines[2:-1]
    assert problems
    assert all(line.startswith("  ") and line.strip() for line in problems)
    assert (UNOPENABLE[typed] or "") in problems[0]
    assert lines[-1].startswith("last.835: valid")


@pytest.mark.parametrize("typed", list(UNOPENABLE))
def test_json_mode_prints_one_object_per_file(refused, capsys, typed):
    assert validation.main(["--json", "first.835", typed, "last.835"]) == 1

    captured = capsys.readouterr()
    assert captured.err == ""
    records = [json.loads(line) for line in captured.out.splitlines()]
    assert [(r["file"], r["valid"]) for r in records] == [
        ("first.835", True),
        (typed, False),
        ("last.835", True),
    ]
    assert records[1]["problems"]
    assert all(problem["message"] for problem in records[1]["problems"])
    assert (UNOPENABLE[typed] or "") in records[1]["problems"][0]["message"]


def test_the_validate_process_reports_every_file(work):
    # the home directory is the temporary one, through HOME
    code, out, err = in_process(
        "x12sdk.validation", *UNOPENABLE, "last.835", before=REFUSE_A835
    )
    assert "Traceback" not in err
    assert (code, err) == (1, "")
    for typed in UNOPENABLE:
        assert f"{typed}: INVALID" in out.splitlines()
    assert out.count(DENIED) == 2  # the two spellings of a.835
    assert "last.835: valid" in out


# --- x12sdk-validate: as before --------------------------------------------


def test_paths_are_not_revealed_when_they_are_not_allowed(work):
    existing = ["~/a.835", "$HOME/a.835", str(work / "first.835")]
    missing = ["~/b.835", "$HOME/b.835", str(work / "b.835"), UNKNOWN_USER]
    results = [check(typed, allow_paths=False) for typed in existing + missing]
    assert_invalid(results[0])
    assert all(result == results[0] for result in results)


@pytest.mark.parametrize("bug", [TypeError, AttributeError, RuntimeError])
def test_an_unrelated_error_is_not_reported_as_a_bad_file(work, monkeypatch, bug):
    def broken(self):
        raise bug("a fault in the library")

    monkeypatch.setattr(validation.X12ModelReader, "models", broken)
    with pytest.raises(bug, match="a fault in the library"):
        check("first.835")


@pytest.mark.parametrize(
    "typed,status,expected",
    [
        ("first.835", 0, "first.835: valid"),
        ("absent.835", 1, "file not found"),
        ("notes.txt", 1, "not an X12 file"),
    ],
)
def test_ordinary_files_are_reported_as_before(work, capsys, typed, status, expected):
    assert validation.main([typed]) == status
    captured = capsys.readouterr()
    assert expected in captured.out
    assert captured.err == ""


# --- x12sdk-generate -o ----------------------------------------------------


def assert_output_refused(result, reason: str) -> None:
    code, out, err = result
    assert "Traceback" not in err
    assert (code, out) == (1, "")
    lines = err.splitlines()
    assert lines[0] == OUTPUT_HEADER
    assert any(reason in line for line in lines[1:]), lines


OUTPUTS = [("nowhere/out.835", errno.ENOENT), (".", errno.EISDIR)]
OUTPUT_IDS = ["no_parent_directory", "is_a_directory"]


@pytest.mark.parametrize("target,code", OUTPUTS, ids=OUTPUT_IDS)
def test_an_output_that_cannot_be_written(work, capsys, target, code):
    status = cli.main(["835", "-o", target])
    assert_output_refused((status, *capsys.readouterr()), os.strerror(code))
    assert not (work / "nowhere").exists()


@needs_permissions
def test_an_output_in_a_closed_directory(locked, capsys):
    status = cli.main(["835", "-o", str(locked / "out.835")])
    assert_output_refused((status, *capsys.readouterr()), os.strerror(errno.EACCES))


@pytest.mark.parametrize("target,code", OUTPUTS, ids=OUTPUT_IDS)
def test_the_generate_process_reports_a_bad_output(work, target, code):
    result = in_process("x12sdk.generate.cli", "835", "-o", target)
    assert_output_refused(result, os.strerror(code))


def test_a_writable_output_holds_the_exact_bytes(work, capsys):
    assert cli.main(["835", "--seed", "7", "--claims", "2", "-o", "out.835"]) == 0
    assert tuple(capsys.readouterr()) == ("", "")
    expected = generate_835(seed=7, claims=2).encode()
    assert (work / "out.835").read_bytes() == expected


def test_a_bad_argument_is_still_a_usage_error(work, capsys):
    with pytest.raises(SystemExit) as raised:
        cli.main(["835", "--claims", "0", "-o", "nowhere/out.835"])
    assert raised.value.code == 2
    captured = capsys.readouterr()
    assert "claims must be at least 1" in captured.err
    assert OUTPUT_HEADER not in captured.err
