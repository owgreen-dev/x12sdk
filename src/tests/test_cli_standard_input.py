"""
``x12sdk -``, which reads X12 from standard input, and the command modules run
with ``python -m``.

Pinned here:
- ``x12sdk -`` prints what it prints for the same content in a file, under every
  output option, with exit status 0;
- standard input is X12 text only: the path of an X12 file is refused, not opened;
- input that cannot be read is reported under a header that names standard input,
  with exit status 1, nothing on standard output and never a traceback;
- a file named "-" is read as "./-";
- a file argument works, or is refused, as before;
- ``python -m`` on a command's module does what the command does, exit status
  included, and importing the module runs nothing.

Every input is a sample under resources/, or a changed copy of one.
"""

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional, Tuple

import pytest

import x12sdk
from x12sdk import cli, tables
from x12sdk.generate import cli as generate_cli

RESOURCES = Path(__file__).parent / "resources"
REMITTANCE = RESOURCES / "835_005010X221A1" / "cob-contractural-adjustment.835"
SAMPLES = [
    REMITTANCE,
    RESOURCES / "271_005010X279A1" / "subscriber-health-benefit-check.271",
    RESOURCES / "837_005010X222A2" / "demo.example6.837",
    RESOURCES / "834_005010X220A1" / "two-employers.834",
]

STDIN_HEADER = "x12sdk: standard input could not be read:"
FILE_HEADER = "x12sdk: the file could not be read:"
NOT_X12 = "standard input is not X12: X12 begins with an ISA segment"

OPTIONS = [[], ["-s"], ["-m"], ["-x"], ["-p"], ["-d"], ["-s", "-p"], ["-x", "-p", "-d"]]

Result = Tuple[Optional[int], str, str]


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def run(capsys, *argv: str, stdin: bytes = b"") -> Result:
    """main() in this process: (exit status, stdout, stderr)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "argv", ["x12sdk", *argv])
        patch.setattr(
            sys, "stdin", io.TextIOWrapper(io.BytesIO(stdin), encoding="utf-8")
        )
        code = cli.main()
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def spawn(command: List[str], stdin: bytes = b"", **env: str) -> Result:
    """A command in a real process, with standard input a pipe."""
    done = subprocess.run(
        command,
        input=stdin,
        capture_output=True,
        env={
            **os.environ,
            "PYTHONPATH": str(Path(x12sdk.__file__).resolve().parents[1]),
            "PYTHONDONTWRITEBYTECODE": "1",
            **env,
        },
        timeout=60,
    )
    return (
        done.returncode,
        done.stdout.decode("utf-8").replace("\r\n", "\n"),
        done.stderr.decode("utf-8").replace("\r\n", "\n"),
    )


def module(name: str, *argv: str) -> List[str]:
    return [sys.executable, "-m", name, *argv]


def console_script(*argv: str) -> List[str]:
    code = "import sys; from x12sdk.cli import main; sys.exit(main())"
    return [sys.executable, "-c", code, *argv]


def assert_refused(result: Result, reason: Optional[str] = None) -> None:
    code, out, err = result
    assert code == 1
    assert out == ""
    assert "Traceback" not in err
    header, *reasons = err.splitlines()
    assert header == STDIN_HEADER
    assert reasons
    assert all(line.startswith("  ") and line.strip() for line in reasons)
    if reason is not None:
        assert reasons == [f"  {reason}"]


# --- the same output as for a file ------------------------------------------


@pytest.mark.parametrize("options", OPTIONS, ids=lambda options: "".join(options))
@pytest.mark.parametrize("sample", SAMPLES, ids=lambda path: path.suffix[1:])
def test_standard_input_prints_what_the_file_prints(capsys, sample, options):
    from_file = run(capsys, *options, str(sample))
    assert from_file[0] == 0
    assert json.loads(from_file[1])
    assert from_file[2] == ""

    assert run(capsys, *options, "-", stdin=sample.read_bytes()) == from_file


@pytest.mark.parametrize("options", [["-s"], ["-m"]], ids=["segments", "models"])
def test_cr_lf_line_breaks(capsys, work, options):
    lines = REMITTANCE.read_text().splitlines()
    assert len(lines) > 10
    content = ("\r\n".join(lines) + "\r\n").encode()
    (work / "crlf.835").write_bytes(content)

    from_file = run(capsys, *options, "crlf.835")
    assert from_file == run(capsys, *options, str(REMITTANCE))
    assert run(capsys, *options, "-", stdin=content) == from_file


@pytest.mark.parametrize("options", [["-s"], ["-m"]], ids=["segments", "models"])
def test_two_interchanges(capsys, work, options):
    one = REMITTANCE.read_bytes().rstrip() + b"\n"
    (work / "two.835").write_bytes(one + one)

    from_file = run(capsys, *options, "two.835")
    assert from_file[0] == 0
    single = json.loads(run(capsys, *options, str(REMITTANCE))[1])
    assert len(json.loads(from_file[1])) == 2 * len(single)
    assert run(capsys, *options, "-", stdin=one + one) == from_file


def test_a_pipe_in_a_real_process(capsys):
    expected = run(capsys, str(REMITTANCE))
    assert spawn(console_script("-"), REMITTANCE.read_bytes()) == expected


# --- standard input is never a path -----------------------------------------


@pytest.mark.parametrize("ending", ["", "\n"], ids=["bare", "newline"])
@pytest.mark.parametrize("options", [[], ["-s"]], ids=["models", "segments"])
def test_a_path_on_standard_input_is_not_opened(capsys, options, ending):
    text = f"{REMITTANCE}{ending}"
    result = run(capsys, *options, "-", stdin=text.encode())
    assert_refused(result, NOT_X12)


@pytest.mark.parametrize("options", [[], ["-s"]], ids=["models", "segments"])
def test_a_path_that_begins_like_x12_is_not_opened(capsys, work, options):
    (work / "ISA.835").write_bytes(REMITTANCE.read_bytes())
    assert run(capsys, *options, "ISA.835")[0] == 0
    assert_refused(run(capsys, *options, "-", stdin=b"ISA.835"))


# --- refusals ---------------------------------------------------------------


@pytest.mark.parametrize("options", [[], ["-s"]], ids=["models", "segments"])
def test_empty_standard_input(capsys, options):
    assert_refused(run(capsys, *options, "-"))


@pytest.mark.parametrize(
    "content",
    [b"INVENTED content\n", b'{"INVENTED": 1}', b"GS*HP*INVENTED~\n"],
    ids=["text", "json", "no_isa"],
)
def test_content_that_is_not_x12_is_not_shown(capsys, content):
    result = run(capsys, "-", stdin=content)
    assert_refused(result, NOT_X12)
    assert "INVENTED" not in result[2]


@pytest.mark.parametrize("length", [3, 50, 104])
@pytest.mark.parametrize("options", [[], ["-s"]], ids=["models", "segments"])
def test_input_cut_inside_the_isa(capsys, options, length):
    content = REMITTANCE.read_bytes()[:length]
    assert_refused(run(capsys, *options, "-", stdin=content))


@pytest.mark.parametrize(
    "old, new",
    [(b"~\nBPR*I*", b"~\nBPR*QQ*"), (b"~\nCLP*", b"~\nZZZ*")],
    ids=["bad_value", "unknown_segment"],
)
def test_an_invalid_document_has_the_problems_of_the_file(capsys, work, old, new):
    good = REMITTANCE.read_bytes()
    assert old in good
    content = good.replace(old, new)
    (work / "invalid.835").write_bytes(content)

    code, out, err = run(capsys, "invalid.835")
    assert (code, out) == (1, "")
    header, *problem_lines = err.splitlines()
    assert header == FILE_HEADER

    result = run(capsys, "-", stdin=content)
    assert_refused(result)
    assert result[2].splitlines()[1:] == problem_lines


@pytest.mark.parametrize(
    "env",
    [
        {"PYTHONUTF8": "0", "PYTHONIOENCODING": "utf-8"},
        pytest.param(
            {"LC_ALL": "C", "PYTHONIOENCODING": ""},
            marks=pytest.mark.skipif(os.name != "posix", reason="a POSIX locale"),
        ),
    ],
    ids=["utf8", "c_locale"],
)
def test_bytes_that_are_not_valid_in_the_encoding(env):
    # in the C locale and in UTF-8 mode (the default from Python 3.15), sys.stdin
    # lets such bytes through, while a file that holds them is refused
    good = REMITTANCE.read_bytes()
    content = good.replace(b"~\nN1*PR*", b"~\nN1*PR*\xff\xfe", 1)
    assert content != good
    assert_refused(spawn(console_script("-s", "-"), content, **env))


@pytest.mark.skipif(os.name != "posix", reason="closes the descriptor with sh")
def test_standard_input_closed_by_the_caller():
    closed = ["/bin/sh", "-c", 'exec "$0" "$@" <&-', *console_script("-")]
    assert_refused(spawn(closed))


# --- "-" and file arguments -------------------------------------------------


def test_a_file_named_dash_needs_a_directory(capsys, work):
    named, piped = SAMPLES[0], SAMPLES[1]
    (work / "-").write_bytes(named.read_bytes())

    assert run(capsys, "./-", stdin=piped.read_bytes()) == run(capsys, str(named))
    assert run(capsys, "-", stdin=piped.read_bytes()) == run(capsys, str(piped))


@pytest.mark.parametrize(
    "name, reason",
    [
        ("absent.835", "no such file"),
        ("notes.txt", "not an x12 file"),
        ("cut.835", ""),
    ],
)
def test_a_refused_file_is_still_called_a_file(capsys, work, name, reason):
    (work / "notes.txt").write_text("hello\n")
    (work / "cut.835").write_bytes(REMITTANCE.read_bytes()[:50])
    # valid X12 on standard input must play no part
    code, out, err = run(capsys, name, stdin=REMITTANCE.read_bytes())
    assert (code, out) == (1, "")
    header, *reasons = err.splitlines()
    assert header == FILE_HEADER
    assert reasons
    assert reason in " ".join(reasons).lower()
    assert "standard input" not in err


def test_help_mentions_standard_input(capsys):
    with pytest.raises(SystemExit) as stopped:
        run(capsys, "--help")
    assert stopped.value.code == 0
    assert "standard input" in " ".join(capsys.readouterr().out.split())


# --- python -m --------------------------------------------------------------


def test_the_main_command_as_a_module(capsys):
    expected = run(capsys, "-s", str(REMITTANCE))
    assert expected[0] == 0
    assert spawn(module("x12sdk.cli", "-s", str(REMITTANCE))) == expected
    assert_refused(spawn(module("x12sdk.cli", "-"), b"hello\n"), NOT_X12)


def test_the_table_command_as_a_module(capsys, work):
    for argument, status in ((str(REMITTANCE), 0), ("absent.835", 2)):
        code = tables.main([argument])
        captured = capsys.readouterr()
        assert code == status
        assert captured.out or captured.err
        assert spawn(module("x12sdk.tables", argument)) == (
            code,
            captured.out,
            captured.err,
        )


def test_the_generate_command_as_a_module(capsys, work):
    argv = ["835", "--seed", "1", "--claims", "1"]
    assert generate_cli.main(argv) == 0
    expected = capsys.readouterr().out
    assert expected.startswith("ISA")
    assert spawn(module("x12sdk.generate.cli", *argv)) == (0, expected, "")

    unwritable = [*argv, "-o", "absent/out.835"]
    assert generate_cli.main(unwritable) == 1
    refusal = capsys.readouterr().err
    assert refusal
    assert spawn(module("x12sdk.generate.cli", *unwritable)) == (1, "", refusal)


def test_importing_the_modules_runs_nothing():
    code = "import x12sdk.cli, x12sdk.tables, x12sdk.generate.cli; print('imported')"
    command = [sys.executable, "-c", code, "--help"]
    assert spawn(command, REMITTANCE.read_bytes()) == (0, "imported\n", "")
