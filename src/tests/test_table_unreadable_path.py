"""
x12sdk-table on a path the operating system cannot open.

Pinned here:
- a path written with "~" is checked expanded but opened unexpanded; the
  resulting OS error is reported as a refusal (exit status 1, which is what the
  traceback gave and what the versioning policy covers), never a traceback,
  and without the "--lenient" hint, which does not apply to an OS error;
- the same file by its absolute path still writes its rows;
- a missing path and a directory keep exit status 2 and their hint.

Every input is a copy of a sample under resources/, written to a temporary directory.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import x12sdk
from x12sdk.tables import main

SAMPLE = (
    Path(__file__).parent
    / "resources"
    / "835_005010X221A1"
    / ("cob-contractural-adjustment.835")
)
HEADER = "x12sdk-table: the file could not be read:"
HINT = "--lenient"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A HOME holding x.835, a copy of the sample."""
    (tmp_path / "x.835").write_bytes(SAMPLE.read_bytes())
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(tmp_path))
    monkeypatch.chdir(tmp_path)  # holds no directory called "~"
    return tmp_path


def run(capsys, *argv):
    try:
        code = main(list(argv))
    except OSError as error:
        pytest.fail(f"main() let an OS error escape as a traceback: {error!r}")
    captured = capsys.readouterr()
    return code, captured.out, captured.err


@pytest.mark.parametrize("flags", [[], ["--lenient"]], ids=["strict", "lenient"])
def test_a_tilde_path_is_refused_with_status_1_and_no_traceback(home, capsys, flags):
    code, out, err = run(capsys, *flags, "~/x.835")
    assert code == 1
    assert out == ""
    assert "Traceback" not in err
    lines = err.splitlines()
    assert lines[0] == HEADER
    assert len(lines) > 1
    assert all(line.startswith("  ") and line.strip() for line in lines[1:])


@pytest.mark.parametrize("flags", [[], ["--lenient"]], ids=["strict", "lenient"])
def test_an_os_error_does_not_carry_the_lenient_hint(home, capsys, flags):
    code, out, err = run(capsys, *flags, "~/x.835")
    assert code == 1
    assert err.startswith(HEADER)
    assert HINT not in err


def test_the_same_file_by_absolute_path_writes_rows(home, capsys):
    code, out, err = run(capsys, str(home / "x.835"))
    assert code == 0
    assert err == ""
    assert len(out.splitlines()) > 1
    assert out.startswith("transaction_set,")


def test_a_missing_path_is_still_status_2_with_the_hint(tmp_path, capsys):
    code, out, err = run(capsys, str(tmp_path / "absent.835"))
    assert code == 2
    assert out == ""
    assert err.splitlines()[0] == HEADER
    assert HINT in err


def test_a_directory_is_still_status_2_with_the_hint(tmp_path, capsys):
    code, out, err = run(capsys, str(tmp_path))
    assert code == 2
    assert out == ""
    assert err.splitlines()[0] == HEADER
    assert HINT in err


def test_the_process_exits_1_without_a_traceback_for_a_tilde_path(home):
    # what the installed console script does, in a real process
    source = str(Path(x12sdk.__file__).resolve().parents[1])
    done = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys; from x12sdk.tables import main; sys.exit(main())",
            "~/x.835",
        ],
        capture_output=True,
        text=True,
        cwd=str(home),
        env={
            **os.environ,
            "PYTHONPATH": source,
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": str(home),
        },
        timeout=120,
    )
    assert done.returncode == 1
    assert done.stdout == ""
    assert "Traceback" not in done.stderr
    assert done.stderr.splitlines()[0] == HEADER
    assert HINT not in done.stderr
