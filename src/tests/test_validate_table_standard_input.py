"""
``x12sdk-validate -`` and ``x12sdk-table -``, which read X12 from standard input.

Pinned here:
- each gives the result, output and exit status of the same content in a file;
  x12sdk-validate calls the source "standard input", and "-" in JSON;
- x12sdk-validate takes "-" among paths, in the order given, but only once;
- standard input is X12 text only: the path of an X12 file is refused, not opened;
- input that cannot be read is refused in words, never with a traceback and
  never with the content;
- a path, "./-" included, never touches standard input.

Every input is a sample under resources/, or a changed copy of one.
"""

import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

import x12sdk
from x12sdk import tables, validation

RESOURCES = Path(__file__).parent / "resources"
REMITTANCE = RESOURCES / "835_005010X221A1" / "generated-mixed-claims.835"
CLAIMS = RESOURCES / "837_005010X222A2" / "demo.example6.837"
ELIGIBILITY = RESOURCES / "271_005010X279A1" / "subscriber-health-benefit-check.271"

GOOD = REMITTANCE.read_bytes()
# the CLP03 of one claim no longer matches its service lines
BAD_CLAIM = GOOD.replace(b"PCN000004*1*2344.05*", b"PCN000004*1*9344.05*")
BAD_ENVELOPE = GOOD.replace(b"~\nGE*1*", b"~\nGE*2*")
UNDECODABLE = GOOD.replace(b"~\nN1*PR*", b"~\nN1*PR*INVENTED\xff\xfe")
assert len({GOOD, BAD_CLAIM, BAD_ENVELOPE, UNDECODABLE}) == 4

NOT_X12 = "standard input is not X12: X12 begins with an ISA segment"
NOT_TEXT = "standard input cannot be read as text"
CLOSED = "standard input is closed"

TABLE_STDIN = "x12sdk-table: standard input could not be read:"
TABLE_FILE = "x12sdk-table: the file could not be read:"


class Result(NamedTuple):
    code: object
    out: str
    err: str


class Untouchable:
    """A standard input that no one may use."""

    def __getattr__(self, name):
        raise AssertionError(f"standard input was used: {name}")


def pipe(content: bytes, errors: str = "strict") -> io.TextIOWrapper:
    return io.TextIOWrapper(io.BytesIO(content), encoding="utf-8", errors=errors)


# standard input that is refused whole: a function that makes it, and the message
REFUSED = [
    pytest.param(lambda: pipe(b""), NOT_X12, id="empty"),
    pytest.param(lambda: pipe(b"INVENTED content\n"), NOT_X12, id="text"),
    pytest.param(lambda: pipe(str(REMITTANCE).encode()), NOT_X12, id="path"),
    pytest.param(
        lambda: pipe(f"{REMITTANCE}\n".encode()), NOT_X12, id="path_and_newline"
    ),
    # as in a file, nothing may come before the ISA
    pytest.param(lambda: pipe(b"\n" + GOOD), NOT_X12, id="leading_newline"),
    pytest.param(lambda: pipe(UNDECODABLE), NOT_TEXT, id="undecodable"),
    # how Python sets up sys.stdin in the C locale and in UTF-8 mode
    pytest.param(
        lambda: pipe(UNDECODABLE, "surrogateescape"), NOT_TEXT, id="surrogates"
    ),
    pytest.param(lambda: None, CLOSED, id="closed"),
]


@pytest.fixture
def work(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "good.835").write_bytes(GOOD)
    (tmp_path / "bad.835").write_bytes(BAD_CLAIM)
    return tmp_path


@pytest.fixture
def run(capsys):
    """Calls a command's main() with ``stdin`` as standard input."""

    def call(main, *argv, stdin) -> Result:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                sys, "stdin", pipe(stdin) if isinstance(stdin, bytes) else stdin
            )
            try:
                code = main(list(argv))
            except SystemExit as stopped:  # argparse
                code = stopped.code
        captured = capsys.readouterr()
        return Result(code, captured.out, captured.err)

    return call


def spawn(name: str, *argv: str, stdin: bytes, **env: str) -> Result:
    """A command's module in a real process, with standard input a pipe."""
    done = subprocess.run(
        [sys.executable, "-m", name, *argv],
        input=stdin,
        capture_output=True,
        env={
            **os.environ,
            "PYTHONPATH": str(Path(x12sdk.__file__).resolve().parents[1]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONIOENCODING": "utf-8",
            **env,
        },
        timeout=60,
    )
    out, err = (
        stream.decode("utf-8").replace("\r\n", "\n")
        for stream in (done.stdout, done.stderr)
    )
    return Result(done.returncode, out, err)


def assert_table_refused(result: Result, reason: str) -> None:
    assert result.code == (1 if reason == CLOSED else 2)
    assert result.out == ""
    assert result.err.splitlines()[:2] == [TABLE_STDIN, f"  {reason}"]
    assert "Traceback" not in result.err
    assert "INVENTED" not in result.err
    assert str(REMITTANCE) not in result.err


# --- x12sdk-validate: the result of the same content in a file --------------


@pytest.mark.parametrize(
    "content, code",
    [
        pytest.param(GOOD, 0, id="835"),
        pytest.param(CLAIMS.read_bytes(), 0, id="837"),
        pytest.param(ELIGIBILITY.read_bytes(), 0, id="271"),
        pytest.param(b"\r\n".join(GOOD.splitlines()), 0, id="cr_lf"),
        pytest.param(BAD_CLAIM, 1, id="bad_claim"),
        pytest.param(GOOD[:50], 1, id="cut_in_the_isa"),
    ],
)
def test_validate_gives_the_result_of_the_file(run, work, content, code):
    (work / "same.x12").write_bytes(content)
    from_file = run(validation.main, "same.x12", stdin=Untouchable())
    assert from_file.code == code
    verdict = "INVALID" if code else "valid — "
    assert from_file.out.startswith(f"same.x12: {verdict}")

    result = run(validation.main, "-", stdin=content)
    assert result == (
        code,
        from_file.out.replace("same.x12: ", "standard input: ", 1),
        "",
    )

    from_file = run(validation.main, "--json", "same.x12", stdin=Untouchable())
    result = run(validation.main, "--json", "-", stdin=content)
    assert (result.code, result.err) == (code, "")
    assert json.loads(result.out) == {**json.loads(from_file.out), "file": "-"}


@pytest.mark.parametrize(
    "files, code",
    [
        (["-", "good.835"], 0),
        (["good.835", "-", "bad.835"], 1),
        (["bad.835", "absent.835", "-"], 1),
    ],
    ids=["first", "between", "last"],
)
def test_validate_reports_every_source_in_order(run, work, files, code):
    text = run(validation.main, *files, stdin=CLAIMS.read_bytes())
    assert (text.code, text.err) == (code, "")
    headings = [line for line in text.out.splitlines() if not line.startswith("  ")]
    names = ["standard input" if name == "-" else name for name in files]
    assert [line.split(":")[0] for line in headings] == names

    result = run(validation.main, "--json", *files, stdin=CLAIMS.read_bytes())
    assert (result.code, result.err) == (code, "")
    found = [json.loads(line) for line in result.out.splitlines()]
    assert [item["file"] for item in found] == files
    piped = found[files.index("-")]
    assert piped["valid"]
    assert [t["transaction_set"] for t in piped["transactions"]] == ["837"]


@pytest.mark.parametrize(
    "argv", [["-", "-"], ["--json", "-", "good.835", "-"]], ids=["text", "json"]
)
def test_validate_refuses_standard_input_twice(run, work, argv):
    result = run(validation.main, *argv, stdin=Untouchable())
    assert (result.code, result.out) == (2, "")
    # not the usage text, which may mention it too
    assert "standard input" in " ".join(result.err.split("error:", 1)[1].split())


@pytest.mark.parametrize("stdin, reason", REFUSED)
def test_validate_reports_a_refusal_and_carries_on(run, work, stdin, reason):
    text = run(validation.main, "-", "good.835", stdin=stdin())
    assert (text.code, text.err) == (1, "")
    heading, problem, following = text.out.splitlines()
    assert heading == "standard input: INVALID"
    assert problem.startswith("  ")
    assert problem.endswith(f": {reason}")
    assert following.startswith("good.835: valid — ")

    result = run(validation.main, "--json", "-", "good.835", stdin=stdin())
    assert (result.code, result.err) == (1, "")
    piped, other = (json.loads(line) for line in result.out.splitlines())
    assert (piped["file"], piped["valid"]) == ("-", False)
    assert piped["transactions"] == []
    assert [problem["message"] for problem in piped["problems"]] == [reason]
    assert (other["file"], other["valid"]) == ("good.835", True)


# --- x12sdk-table: the output of the same content in a file -----------------


@pytest.mark.parametrize(
    "content, options, code",
    [
        pytest.param(GOOD, [], 0, id="835"),
        pytest.param(CLAIMS.read_bytes(), [], 0, id="837"),
        pytest.param(b"\r\n".join(GOOD.splitlines()), [], 0, id="cr_lf"),
        pytest.param(GOOD, ["--lenient"], 0, id="lenient"),
        pytest.param(BAD_CLAIM, ["--lenient"], 1, id="lenient_bad_claim"),
    ],
)
def test_table_writes_the_rows_of_the_file(run, work, content, options, code):
    (work / "same.x12").write_bytes(content)
    from_file = run(tables.main, *options, "same.x12", stdin=Untouchable())
    assert from_file.code == code
    assert len(from_file.out.splitlines()) > 1
    assert bool(from_file.err) == bool(code)
    assert run(tables.main, *options, "-", stdin=content) == from_file

    to_file = run(tables.main, *options, "-", "-o", "out.csv", stdin=content)
    assert (to_file.code, to_file.out) == (code, "")
    rows = len(from_file.out.splitlines()) - 1
    assert to_file.err == f"{rows} rows written to out.csv\n{from_file.err}"
    assert (work / "out.csv").read_text() == from_file.out


@pytest.mark.parametrize(
    "content, options",
    [
        pytest.param(BAD_CLAIM, [], id="bad_claim"),
        pytest.param(BAD_ENVELOPE, [], id="bad_envelope"),
        pytest.param(BAD_ENVELOPE, ["--lenient"], id="bad_envelope_lenient"),
        pytest.param(GOOD[:50], [], id="cut_in_the_isa"),
    ],
)
def test_table_gives_the_problems_of_the_file(run, work, content, options):
    (work / "same.x12").write_bytes(content)
    from_file = run(tables.main, *options, "same.x12", stdin=Untouchable())
    assert from_file[:2] == (2, "")
    header, *problems = from_file.err.splitlines()
    assert header == TABLE_FILE
    assert problems

    result = run(tables.main, *options, "-", "-o", "out.csv", stdin=content)
    assert result[:2] == (2, "")
    assert result.err.splitlines() == [TABLE_STDIN, *problems]
    assert not (work / "out.csv").exists()


@pytest.mark.parametrize("stdin, reason", REFUSED)
def test_table_refuses_what_it_cannot_read(run, stdin, reason):
    assert_table_refused(run(tables.main, "-", stdin=stdin()), reason)
    assert_table_refused(run(tables.main, "--lenient", "-", stdin=stdin()), reason)


# --- paths and standard input are kept apart --------------------------------


def test_a_path_that_begins_like_x12_is_not_opened(run, work):
    (work / "ISA.835").write_bytes(GOOD)
    assert run(validation.main, "ISA.835", stdin=Untouchable()).code == 0

    checked = run(validation.main, "-", stdin=b"ISA.835")
    assert (checked.code, checked.err) == (1, "")
    assert checked.out.startswith("standard input: INVALID\n")
    table = run(tables.main, "-", stdin=b"ISA.835")
    assert table[:2] == (2, "")
    assert table.err.startswith(f"{TABLE_STDIN}\n")


def test_a_file_named_dash_needs_a_directory(run, work):
    (work / "-").write_bytes(GOOD)
    piped = CLAIMS.read_bytes()

    checked = run(validation.main, "./-", "-", stdin=piped)
    assert checked.code == 0
    named, standard = checked.out.splitlines()
    assert named.startswith("./-: valid — 1 transaction (835")
    assert standard.startswith("standard input: valid — 1 transaction (837")

    from_file = run(tables.main, "good.835", stdin=Untouchable())
    assert run(tables.main, "./-", stdin=Untouchable()) == from_file
    from_pipe = run(tables.main, str(CLAIMS), stdin=Untouchable())
    assert run(tables.main, "-", stdin=piped) == from_pipe


@pytest.mark.parametrize(
    "name, reason",
    [("absent.835", "no such file: absent.835"), ("notes.txt", "not an X12 file")],
)
def test_table_still_calls_a_refused_file_a_file(run, work, name, reason):
    (work / "notes.txt").write_text("hello\n")
    result = run(tables.main, name, stdin=Untouchable())
    assert result[:2] == (2, "")
    header, first, *_ = result.err.splitlines()
    assert header == TABLE_FILE
    assert first.startswith(f"  {reason}")
    assert "standard input" not in result.err


@pytest.mark.parametrize("module", [validation, tables], ids=["validate", "table"])
def test_help_mentions_reading_standard_input(run, module):
    result = run(module.main, "--help", stdin=Untouchable())
    assert result.code == 0
    # x12sdk-table names standard output and standard error there already
    assert "standard input" in " ".join(result.out.split())


# --- real processes ---------------------------------------------------------


@pytest.mark.parametrize("module", [validation, tables], ids=["validate", "table"])
def test_a_pipe_in_a_real_process(run, module):
    expected = run(module.main, str(REMITTANCE), stdin=Untouchable())
    assert expected.code == 0
    out = expected.out.replace(f"{REMITTANCE}: ", "standard input: ")
    assert spawn(module.__name__, "-", stdin=GOOD) == (0, out, "")


@pytest.mark.skipif(os.name != "posix", reason="a POSIX locale")
def test_undecodable_bytes_in_the_c_locale():
    # sys.stdin lets such bytes through here
    env = {"LC_ALL": "C", "PYTHONIOENCODING": ""}
    result = spawn("x12sdk.tables", "-", stdin=UNDECODABLE, **env)
    assert_table_refused(result, NOT_TEXT)
