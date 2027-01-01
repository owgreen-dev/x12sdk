"""
Paths typed with "~" or a variable, and text the output encoding cannot hold.

Pinned here:
- the readers, ``check``, ``read_lines`` and the commands read a file typed as
  "~/a.835" or "$HOME/a.835" as they read it by its full path;
- a file whose own name holds a "$" or a "~" is read too, and a name that
  exists as typed is the one used, even when the expanded name exists as well:
  a directory or an unreadable file there is reported as what it is, and a
  dangling link or a FIFO is refused;
- with ``allow_paths=False`` no path is looked up or opened, and the answer is
  the same for an existing file and a missing one;
- a name no path can hold (a lone surrogate, a null byte) never raises;
- ``x12sdk-validate`` shows characters its output cannot encode as escapes and
  still reports every file, unless the output has an error handler of its own;
- ``x12sdk-generate`` and ``x12sdk-table`` report text that the output cannot
  encode on standard error with exit status 1, never a traceback, and neither
  create nor change the output file;
- a program may call each ``main`` with any object that can be written to as
  standard output.

Every input is generated, or invented, in a temporary directory.
"""

import builtins
import codecs
import contextlib
import errno
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

import pytest

import x12sdk
from x12sdk import cli, tables, validation
from x12sdk.generate import cli as generate_cli
from x12sdk.generate import generate_835
from x12sdk.io import X12ModelReader, X12SegmentReader
from x12sdk.support import is_x12_file
from x12sdk.tables import read_lines
from x12sdk.validation import check

ACCENTED = "Se\u00f1al Health"
ONE_CLAIM = generate_835(seed=1, claims=1)
TWO_CLAIMS = generate_835(seed=2, claims=2)
UNBALANCED = ONE_CLAIM.replace("CLP*PCN000001*1*", "CLP*PCN000001*1*9", 1)

HOME_PATHS = ["~/a.835", "$HOME/a.835", "${HOME}/a.835"]

COMMANDS = {
    "x12sdk": "x12sdk.cli",
    "x12sdk-generate": "x12sdk.generate.cli",
    "x12sdk-table": "x12sdk.tables",
    "x12sdk-validate": "x12sdk.validation",
}

# Python must neither switch to UTF-8 mode nor replace the C locale
ASCII_LOCALE = {"LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}


@pytest.fixture
def work(tmp_path, monkeypatch):
    """The current directory, beside a home directory holding a.835."""
    home = tmp_path / "home"
    here = tmp_path / "here"
    home.mkdir()
    here.mkdir()
    (home / "a.835").write_text(ONE_CLAIM)
    (here / "first.835").write_text(ONE_CLAIM)
    (here / "last.835").write_text(TWO_CLAIMS)
    for name in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(name, str(home))
    monkeypatch.setenv("U", "zz")
    monkeypatch.chdir(here)
    return here


class Ran(NamedTuple):
    code: int
    out: str
    err: str


def in_process(command: str, *argv: str, **env: str) -> Ran:
    """
    A command in a real process, writing UTF-8 unless ``env`` says otherwise.

    The arguments travel as ASCII JSON, so the command gets exactly these
    strings whatever the locale of the process is. What it writes is decoded
    as PYTHONIOENCODING says, with a byte that does not decode as a surrogate.
    """
    launcher = (
        "import json, sys; sys.argv[1:] = json.loads(sys.argv[1]); "
        f"from {COMMANDS[command]} import main; sys.exit(main())"
    )
    done = subprocess.run(
        [sys.executable, "-c", launcher, json.dumps(argv)],
        capture_output=True,
        env={
            **os.environ,
            "PYTHONPATH": str(Path(x12sdk.__file__).resolve().parents[1]),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            **env,
        },
        timeout=120,
    )
    encoding = env.get("PYTHONIOENCODING", "utf-8").partition(":")[0]
    # Windows ends lines with CR LF
    out, err = (
        stream.decode(encoding, "surrogateescape").replace(os.linesep, "\n")
        for stream in (done.stdout, done.stderr)
    )
    return Ran(done.returncode, out, err)


@pytest.fixture
def ascii_locale():
    """
    The environment of a process whose files are opened as ASCII, and the
    name of the encoding they are opened with.
    """
    probe = "import os; print(open(os.devnull).encoding)"
    done = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        env={**os.environ, **ASCII_LOCALE},
        timeout=120,
    )
    encoding = done.stdout.strip()
    assert encoding, done.stderr
    try:
        ACCENTED.encode(encoding)
    except UnicodeEncodeError:
        return ASCII_LOCALE, encoding
    pytest.skip(f"files are opened as {encoding} here, also in the C locale")


def segments(source, **options):
    with X12SegmentReader(source, **options) as reader:
        return list(reader.segments())


def models(source, **options):
    with X12ModelReader(source, **options) as reader:
        return [model.model_dump() for model in reader.models()]


READS = [segments, models, read_lines, check]
READ_IDS = ["segments", "models", "read_lines", "check"]


def run(capsys, monkeypatch, command: str, *argv: str) -> Ran:
    """main() in this process."""
    if command == "x12sdk":
        monkeypatch.setattr(sys, "argv", ["x12sdk", *argv])
        code = cli.main()
    else:
        module = tables if command == "x12sdk-table" else validation
        code = module.main(list(argv))
    captured = capsys.readouterr()
    return Ran(code, captured.out, captured.err)


READ_COMMANDS = [
    ("x12sdk", []),
    ("x12sdk", ["-s"]),
    ("x12sdk-validate", []),
    ("x12sdk-validate", ["--json"]),
    ("x12sdk-table", []),
    ("x12sdk-table", ["--lenient"]),
]
READ_COMMAND_IDS = [" ".join([name, *flags]) for name, flags in READ_COMMANDS]


# --- a path typed with "~" or a variable -----------------------------------


@pytest.mark.parametrize("read", READS, ids=READ_IDS)
@pytest.mark.parametrize("typed", HOME_PATHS)
def test_a_home_path_reads_like_the_full_path(work, read, typed):
    full = read(str(work.parent / "home" / "a.835"))
    assert full
    assert read(typed) == full


@pytest.mark.parametrize("command,flags", READ_COMMANDS, ids=READ_COMMAND_IDS)
@pytest.mark.parametrize("typed", HOME_PATHS)
def test_the_commands_read_a_home_path(
    work, capsys, monkeypatch, command, flags, typed
):
    monkeypatch.chdir(work.parent / "home")
    plain = run(capsys, monkeypatch, command, *flags, "a.835")
    assert (plain.code, plain.err) == (0, "")
    monkeypatch.chdir(work)
    result = run(capsys, monkeypatch, command, *flags, typed)
    # x12sdk-validate prints the path as typed; the others print no path
    assert result == plain._replace(out=plain.out.replace("a.835", typed))


@pytest.mark.parametrize("command", ["x12sdk", "x12sdk-table", "x12sdk-validate"])
def test_the_process_reads_a_home_path(work, command):
    result = in_process(command, "~/a.835")
    assert "Traceback" not in result.err
    assert (result.code, result.err) == (0, "")
    assert result.out


# --- a file whose own name holds "$" or "~" --------------------------------

OWN_NAMES = ["a$U.835", "a${U}.835", "~odd.835", "~/b.835"]


def write_as_typed(work: Path, name: str, content: str) -> None:
    """A file with exactly this name; "~/b.835" is in a directory named "~"."""
    path = work / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(content)


@pytest.mark.parametrize("read", READS, ids=READ_IDS)
@pytest.mark.parametrize("name", OWN_NAMES)
def test_a_file_whose_own_name_looks_expandable(work, read, name):
    write_as_typed(work, name, TWO_CLAIMS)
    assert is_x12_file(name) is True
    assert read(name) == read(str(work / "last.835"))


@pytest.mark.parametrize("command,flags", READ_COMMANDS, ids=READ_COMMAND_IDS)
@pytest.mark.parametrize("name", ["a$U.835", "~odd.835"])
def test_the_commands_read_a_file_whose_own_name_looks_expandable(
    work, capsys, monkeypatch, command, flags, name
):
    write_as_typed(work, name, TWO_CLAIMS)
    plain = run(capsys, monkeypatch, command, *flags, "last.835")
    result = run(capsys, monkeypatch, command, *flags, name)
    assert result == plain._replace(out=plain.out.replace("last.835", name))
    assert result.code == 0


# the name as typed -> the file it expands to, both of them existing
BOTH = {"a$U.835": "azz.835", "~/a.835": "../home/a.835"}


@pytest.mark.parametrize("read", READS, ids=READ_IDS)
@pytest.mark.parametrize("name", list(BOTH))
def test_the_name_as_typed_comes_first(work, read, name):
    (work / BOTH[name]).write_text(ONE_CLAIM)
    write_as_typed(work, name, TWO_CLAIMS)
    assert read(name) == read(str(work / "last.835"))


@pytest.mark.parametrize("name", list(BOTH))
def test_the_name_as_typed_comes_first_when_it_is_not_x12(work, name):
    (work / BOTH[name]).write_text(ONE_CLAIM)
    write_as_typed(work, name, "hello\n")
    assert is_x12_file(name) is False
    result = check(name)
    assert result.valid is False
    assert "not an X12 file" in result.problems[0].message


@pytest.mark.parametrize("command,status", [("x12sdk", 1), ("x12sdk-table", 2)])
@pytest.mark.parametrize("name", list(BOTH))
def test_the_commands_say_that_the_name_as_typed_is_not_x12(
    work, capsys, monkeypatch, command, status, name
):
    (work / BOTH[name]).write_text(ONE_CLAIM)
    write_as_typed(work, name, "hello\n")
    result = run(capsys, monkeypatch, command, name)
    assert (result.code, result.out) == (status, "")
    assert f"  not an X12 file: {name}" in result.err.splitlines()


@pytest.mark.parametrize("name", list(BOTH))
def test_the_name_as_typed_comes_first_when_the_other_is_not_x12(work, name):
    (work / BOTH[name]).write_text("hello\n")
    write_as_typed(work, name, TWO_CLAIMS)
    assert is_x12_file(name) is True
    assert check(name) == check(str(work / "last.835"))


def assert_reported_as_typed(name: str, capsys, validate: str, table: str) -> None:
    """The problem each command gives for ``name``, and its exit status."""
    assert validation.main([name, "last.835"]) == 1
    captured = capsys.readouterr()
    assert captured.err == ""
    lines = captured.out.splitlines()
    assert lines[:-1] == [f"{name}: INVALID", f"  file: {validate}"]
    assert lines[-1].startswith("last.835: valid")

    assert tables.main([name]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.splitlines()[:2] == [
        "x12sdk-table: the file could not be read:",
        f"  {table}",
    ]


@pytest.mark.parametrize("name", list(BOTH))
def test_a_directory_at_the_name_as_typed(work, capsys, name):
    (work / BOTH[name]).write_text(ONE_CLAIM)
    (work / name).mkdir(parents=True)
    # x12sdk-validate has the same words for a directory by any name
    assert_reported_as_typed(
        name,
        capsys,
        "not an X12 file: X12 begins with an ISA segment",
        f"{name} is a directory",
    )


@pytest.mark.parametrize("name", list(BOTH))
def test_an_unreadable_file_at_the_name_as_typed(work, capsys, name):
    (work / BOTH[name]).write_text(ONE_CLAIM)
    write_as_typed(work, name, TWO_CLAIMS)
    path = work / name
    path.chmod(0)
    try:
        try:
            path.open("rb").close()
        except PermissionError:
            pass
        else:
            pytest.skip("needs file permissions that bind the current user")
        reason = os.strerror(errno.EACCES)
        assert_reported_as_typed(
            name,
            capsys,
            f"cannot be opened or read: {reason}",
            f"cannot open {name}: {reason}",
        )
    finally:
        path.chmod(0o600)


REFUSALS = [("x12sdk", 1), ("x12sdk-table", 2), ("x12sdk-validate", 1)]


@pytest.mark.parametrize("command,status", REFUSALS)
@pytest.mark.parametrize("name", list(BOTH))
def test_a_dangling_link_at_the_name_as_typed(
    work, capsys, monkeypatch, command, status, name
):
    (work / BOTH[name]).write_text(ONE_CLAIM)
    (work / name).parent.mkdir(exist_ok=True)
    try:
        (work / name).symlink_to("gone.835")
    except OSError:
        pytest.skip("this system does not allow symbolic links here")
    assert is_x12_file(name) is False
    result = run(capsys, monkeypatch, command, name)
    assert result.code == status
    assert name in result.out + result.err
    assert "PCN000001" not in result.out  # the claim in the other file


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs FIFOs")
@pytest.mark.parametrize("command,status", REFUSALS)
@pytest.mark.parametrize("name", list(BOTH))
def test_a_fifo_at_the_name_as_typed(work, command, status, name):
    (work / BOTH[name]).write_text(ONE_CLAIM)
    (work / name).parent.mkdir(exist_ok=True)
    os.mkfifo(work / name)
    # nothing writes to the FIFO, so opening it would block until the timeout
    result = in_process(command, name)
    assert "Traceback" not in result.err
    assert result.code == status
    assert "PCN000001" not in result.out


# --- paths that are not allowed --------------------------------------------


@pytest.mark.parametrize("read", READS, ids=READ_IDS)
def test_a_path_that_is_not_allowed_is_never_looked_up(work, monkeypatch, read):
    write_as_typed(work, "a$U.835", ONE_CLAIM)
    write_as_typed(work, "~odd.835", ONE_CLAIM)
    existing = [*HOME_PATHS, "a$U.835", "~odd.835", str(work / "first.835")]
    missing = ["~/no.835", "$HOME/no.835", "no$U.835", "~no.835", str(work / "no.835")]
    touched = []

    def watched(original):
        def call(path, *args, **kwargs):
            if str(path).endswith(".835"):
                touched.append(path)
            return original(path, *args, **kwargs)

        return call

    def answer(source):
        try:
            return read(source, allow_paths=False)
        except ValueError as error:
            return str(error)

    for module, name in [
        (builtins, "open"),
        (io, "open"),
        (os, "open"),
        (os, "stat"),
        (os, "lstat"),
    ]:
        monkeypatch.setattr(module, name, watched(getattr(module, name)))
    os.stat("first.835")
    assert touched == ["first.835"]  # the watch does see a path
    touched.clear()

    answers = [answer(source) for source in existing + missing]
    monkeypatch.undo()

    assert touched == []
    assert all(given == answers[0] for given in answers)
    if read is check:
        assert answers[0].valid is False
    else:
        assert "allow_paths=False" in answers[0]


# --- a "~" name no path can hold -------------------------------------------

LONE_SURROGATES = ["~\ud800/x", "~\udce9/a.835", "~\ud800"]


@pytest.mark.parametrize("source", LONE_SURROGATES, ids=ascii)
def test_a_lone_surrogate_after_a_tilde_never_raises(work, source):
    assert is_x12_file(source) is False
    result = check(source)
    assert result.valid is False
    assert result.transactions == []
    assert result.problems


@pytest.mark.parametrize(
    "command,status", [("x12sdk", 1), ("x12sdk-table", 2), ("x12sdk-validate", 1)]
)
def test_the_commands_refuse_a_tilde_name_that_is_not_utf8(work, command, status):
    result = in_process(command, "~\udce9/a.835")
    assert "Traceback" not in result.err
    assert result.code == status
    assert "~\\udce9/a.835" in result.out + result.err


@pytest.mark.parametrize(
    "command,flags,status",
    [("x12sdk", [], 1), ("x12sdk-table", [], 2), ("x12sdk-table", ["--lenient"], 2)],
    ids=["x12sdk", "table", "table-lenient"],
)
@pytest.mark.parametrize("source", ["~\ud800/x", "\ud800", "a\0b"], ids=ascii)
def test_the_commands_refuse_a_name_no_path_can_hold(
    work, capsys, monkeypatch, command, flags, status, source
):
    result = run(capsys, monkeypatch, command, *flags, source)
    assert (result.code, result.out) == (status, "")
    header, *problems = result.err.splitlines()
    assert header == f"{command}: the file could not be read:"
    assert problems and all(line.strip() for line in problems)


# --- x12sdk-validate: characters the output cannot encode ------------------


def test_validate_keeps_its_dash_on_a_utf8_output(work):
    result = in_process("x12sdk-validate", "first.835", "last.835")
    assert result == (
        0,
        "first.835: valid \u2014 1 transaction (835), 1 claim\n"
        "last.835: valid \u2014 1 transaction (835), 2 claims\n",
        "",
    )


def test_validate_escapes_what_an_ascii_output_cannot_hold(work):
    (work / "bad.835").write_text(UNBALANCED)
    files = ["first.835", "bad.835", "se\u00f1al.835", "last.835"]
    plain = in_process("x12sdk-validate", *files)
    assert (plain.code, plain.err) == (1, "")
    # the dash, the mark between two loops, and a name
    assert all(character in plain.out for character in "\u2014\u203a\u00f1")

    result = in_process("x12sdk-validate", *files, PYTHONIOENCODING="ascii")
    assert "Traceback" not in result.err
    assert (result.code, result.err) == (1, "")
    assert result.out == plain.out.encode("ascii", "backslashreplace").decode()


@pytest.mark.parametrize(
    "encoding,start",
    [
        ("cp1250", "se\\xf1al.835: valid \u2014 "),
        ("cp437", "se\u00f1al.835: valid \\u2014 "),
    ],
    ids=["cp1250", "cp437"],
)
def test_validate_escapes_only_what_another_output_cannot_hold(work, encoding, start):
    # one line with both: cp1250 holds the dash and not the accented letter;
    # cp437 the reverse
    (work / "se\u00f1al.835").write_text(ONE_CLAIM)
    result = in_process("x12sdk-validate", "se\u00f1al.835", PYTHONIOENCODING=encoding)
    assert result == (0, f"{start}1 transaction (835), 1 claim\n", "")


def test_validate_exits_0_on_an_ascii_output_when_every_file_is_valid(work):
    files = ["first.835", "last.835"]
    result = in_process("x12sdk-validate", *files, PYTHONIOENCODING="ascii")
    assert "Traceback" not in result.err
    assert (result.code, result.err) == (0, "")
    assert [line.split(" ")[:2] for line in result.out.splitlines()] == [
        ["first.835:", "valid"],
        ["last.835:", "valid"],
    ]
    assert result.out.isascii()


@pytest.mark.parametrize("encoding", ["utf-8", "ascii"])
def test_validate_shows_a_name_that_is_not_utf8(work, encoding):
    files = ["first.835", "caf\udce9.835", "last.835"]
    result = in_process("x12sdk-validate", *files, PYTHONIOENCODING=encoding)
    assert "Traceback" not in result.err
    assert (result.code, result.err) == (1, "")
    lines = result.out.splitlines()
    assert lines[0].startswith("first.835: valid")
    assert lines[1:-1] == ["caf\\udce9.835: INVALID", "  file: file not found"]
    assert lines[-1].startswith("last.835: valid")


def test_validate_reads_a_file_whose_name_is_not_utf8(work):
    name = "caf\udce9.835"
    try:
        (work / name).write_text(ONE_CLAIM)
    except (OSError, ValueError):
        pytest.skip("this file system does not allow such a name")
    result = in_process("x12sdk-validate", name)
    assert "Traceback" not in result.err
    assert (result.code, result.err) == (0, "")
    assert result.out.startswith("caf\\udce9.835: valid \u2014 ")


@pytest.mark.parametrize("encoding", ["utf-8", "ascii"])
def test_validate_json_is_the_same_on_any_output(work, encoding):
    files = ["first.835", "caf\udce9.835", "se\u00f1al.835"]
    result = in_process("x12sdk-validate", "--json", *files, PYTHONIOENCODING=encoding)
    assert (result.code, result.err) == (1, "")
    records = [json.loads(line) for line in result.out.splitlines()]
    assert [record["file"] for record in records] == files


# --- x12sdk-generate and x12sdk-table: an output that cannot hold the text --


def table_argv(payer: str = ACCENTED) -> list:
    # X12 text as the argument: a file is read with the same encoding the
    # output is written with, so whatever was read from one can be written
    return [generate_835(seed=1, claims=1, payer_name=payer)]


WRITERS = {
    "x12sdk-generate": ["835", "--payer-name", ACCENTED],
    "x12sdk-table": table_argv(),
}


def snapshot(directory: Path) -> dict:
    return {path.name: path.read_bytes() for path in directory.iterdir()}


# In what each of WRITERS writes: the payer name, the part of it that is the
# same when the accent is escaped, and a claim number
WRITTEN = [ACCENTED, "al Health", "PCN000001"]


def codec_name(word: str) -> str:
    try:
        return codecs.lookup(word).name
    except LookupError:
        return ""


def assert_refused(result: Ran, header: str, encoding: str) -> None:
    """One reason under the header: it names the encoding and shows no text."""
    assert "Traceback" not in result.err
    assert (result.code, result.out) == (1, "")
    assert [text for text in WRITTEN if text in result.err] == []
    first, reason = result.err.splitlines()
    assert first == header
    # an encoding has several names: US-ASCII and ascii, for example
    assert codecs.lookup(encoding).name in map(codec_name, reason.split())


def assert_output_refused(result: Ran, command: str, encoding: str) -> None:
    header = f"{command}: the output file could not be written:"
    assert_refused(result, header, encoding)


@pytest.mark.parametrize("command", list(WRITERS))
def test_what_a_refusal_must_not_show_is_in_the_output(work, command):
    # otherwise its absence from standard error would say nothing
    result = in_process(command, *WRITERS[command])
    assert (result.code, result.err) == (0, "")
    assert [text for text in WRITTEN if text not in result.out] == []


@pytest.mark.parametrize("command", list(WRITERS))
@pytest.mark.parametrize("before", [None, b"kept\n"], ids=["new", "existing"])
def test_an_output_file_that_cannot_hold_the_text(work, ascii_locale, command, before):
    if before is not None:
        (work / "out.txt").write_bytes(before)
    files = snapshot(work)
    env, encoding = ascii_locale
    result = in_process(command, *WRITERS[command], "-o", "out.txt", **env)
    assert_output_refused(result, command, encoding)
    assert snapshot(work) == files  # nothing new, nothing changed


@pytest.mark.parametrize("before", [None, b"kept\n"], ids=["new", "existing"])
def test_a_name_that_is_not_text_is_still_a_usage_error(work, before):
    # as an argument that is not UTF-8 arrives: the generator refuses it
    if before is not None:
        (work / "out.txt").write_bytes(before)
    files = snapshot(work)
    argv = ["835", "--payer-name", "Se\udcf1al Health", "-o", "out.txt"]
    result = in_process("x12sdk-generate", *argv)
    assert "Traceback" not in result.err
    assert (result.code, result.out) == (2, "")
    assert "x12sdk-generate: error:" in result.err
    assert snapshot(work) == files


def assert_stdout_refused(result: Ran, command: str) -> None:
    header = f"{command}: cannot write to standard output:"
    assert_refused(result, header, "ascii")


@pytest.mark.parametrize("command", list(WRITERS))
def test_a_standard_output_that_cannot_hold_the_text(work, command):
    result = in_process(command, *WRITERS[command], PYTHONIOENCODING="ascii")
    assert_stdout_refused(result, command)


def test_a_table_from_a_file_that_standard_output_cannot_hold(work):
    (work / "accented.835").write_text(table_argv()[0], encoding="utf-8")
    plain = in_process("x12sdk-table", "accented.835")
    assert (plain.code, plain.err) == (0, "")
    assert [text for text in WRITTEN if text not in plain.out] == []
    result = in_process("x12sdk-table", "accented.835", PYTHONIOENCODING="ascii")
    assert_stdout_refused(result, "x12sdk-table")


# --- as before -------------------------------------------------------------


def test_generate_writes_the_same_bytes_as_before(work):
    argv = WRITERS["x12sdk-generate"]
    text = generate_835(payer_name=ACCENTED)
    assert in_process("x12sdk-generate", *argv) == (0, text + "\n", "")

    # longer than the new content, which must replace all of it
    (work / "out.txt").write_bytes(b"x" * 100_000)
    assert in_process("x12sdk-generate", *argv, "-o", "out.txt") == (0, "", "")
    expected = text.replace("\n", os.linesep).encode("utf-8")
    assert (work / "out.txt").read_bytes() == expected


def test_table_writes_the_same_bytes_as_before(work):
    argv = WRITERS["x12sdk-table"]
    expected = io.StringIO()
    rows = tables.write_csv(argv[0], expected)
    assert ACCENTED in expected.getvalue()

    printed = in_process("x12sdk-table", *argv)
    assert (printed.code, printed.err) == (0, "")
    assert printed.out.splitlines() == expected.getvalue().splitlines()

    (work / "out.txt").write_bytes(b"x" * 100_000)
    result = in_process("x12sdk-table", *argv, "-o", "out.txt")
    assert result == (0, "", f"{rows} rows written to out.txt\n")
    assert (work / "out.txt").read_bytes() == expected.getvalue().encode("utf-8")


@pytest.mark.parametrize("command", list(WRITERS))
def test_an_output_that_is_a_link_is_written_through(work, command):
    (work / "real.txt").write_bytes(b"old\n")
    try:
        (work / "out.txt").symlink_to("real.txt")
    except OSError:
        pytest.skip("this system does not allow symbolic links here")
    assert in_process(command, *WRITERS[command], "-o", "out.txt").code == 0
    assert (work / "out.txt").is_symlink()
    assert ACCENTED in (work / "real.txt").read_text(encoding="utf-8")


MAINS = {
    "validate": (validation.main, ["first.835"], "first.835: valid \u2014 "),
    "generate": (generate_cli.main, WRITERS["x12sdk-generate"], ACCENTED),
    "table": (tables.main, WRITERS["x12sdk-table"], ACCENTED),
}
each_main = pytest.mark.parametrize(
    "main,argv,expected", list(MAINS.values()), ids=list(MAINS)
)


def printed_by(main, argv) -> str:
    """What main() prints to an ordinary text stream."""
    with contextlib.redirect_stdout(io.StringIO()) as printed:
        assert main(argv) == 0
    return printed.getvalue()


@each_main
def test_the_commands_print_to_a_stream_without_an_encoding(work, main, argv, expected):
    # as when a program calls main() with standard output redirected
    assert expected in printed_by(main, argv)


class WriteOnly:
    """The least a standard output needs."""

    def __init__(self):
        self.text = ""

    def write(self, text):
        self.text += text
        return len(text)

    def flush(self):
        pass


@each_main
def test_the_commands_print_to_an_object_that_only_writes(work, main, argv, expected):
    with contextlib.redirect_stdout(WriteOnly()) as printed:
        assert main(argv) == 0
    assert expected in printed.text
    assert printed.text == printed_by(main, argv)


@each_main
@pytest.mark.parametrize("encoding", ["no-such-encoding", "", 7], ids=repr)
def test_the_commands_print_whatever_encoding_is_declared(
    work, main, argv, expected, encoding
):
    declared = type("Declared", (io.StringIO,), {"encoding": encoding})
    with contextlib.redirect_stdout(declared()) as printed:
        assert printed.encoding == encoding
        assert main(argv) == 0
    assert expected in printed.getvalue()
    assert printed.getvalue() == printed_by(main, argv)


def test_validate_escapes_a_name_on_a_codec_writer(work):
    raw = io.BytesIO()
    with contextlib.redirect_stdout(codecs.getwriter("utf-8")(raw)):
        assert validation.main(["first.835", "caf\udce9.835", "last.835"]) == 1
    lines = raw.getvalue().decode("utf-8").splitlines()
    assert lines[0].startswith("first.835: valid \u2014 ")
    assert lines[1:-1] == ["caf\\udce9.835: INVALID", "  file: file not found"]
    assert lines[-1].startswith("last.835: valid \u2014 ")


MOST_WRITES = 50


class CountedWriter(io.TextIOWrapper):
    """A text stream that stops a caller which never stops trying."""

    writes = 0

    def write(self, text):
        self.writes += 1
        assert self.writes <= MOST_WRITES, "still writing"
        return super().write(text)


def test_validate_escapes_text_whose_line_ends_the_output_changes(work):
    # X12 text as the argument is shown as it was given. Each line end before
    # the accented name becomes two characters in what the stream encodes.
    text = generate_835(seed=1, claims=1, payer_name=ACCENTED)
    assert "\n" in text[: text.index(ACCENTED)]
    raw = io.BytesIO()
    stream = CountedWriter(raw, encoding="ascii", newline="\r\n")
    with contextlib.redirect_stdout(stream):
        assert validation.main([text, "last.835"]) == 0
    stream.flush()
    expected = (
        f"{text}: valid \u2014 1 transaction (835), 1 claim\n"
        "last.835: valid \u2014 1 transaction (835), 2 claims\n"
    )
    assert raw.getvalue() == expected.replace("\n", "\r\n").encode(
        "ascii", "backslashreplace"
    )


class RefusesEverything(WriteOnly):
    """A stream that cannot encode any text, plain ASCII included."""

    writes = 0

    def write(self, text):
        self.writes += 1
        assert self.writes <= MOST_WRITES, "still writing"
        raise UnicodeEncodeError("none", text, 0, 1, "nothing can be encoded")


def test_validate_gives_up_on_an_output_that_refuses_ascii(work):
    # no escape can help, so the error is raised and not tried again for ever
    with contextlib.redirect_stdout(RefusesEverything()):
        with pytest.raises(UnicodeEncodeError):
            validation.main(["first.835"])


def test_validate_writes_the_original_byte_when_the_output_allows_it(work):
    files = ["caf\udce9.835", "last.835"]
    result = in_process(
        "x12sdk-validate", *files, PYTHONIOENCODING="utf-8:surrogateescape"
    )
    assert (result.code, result.err) == (1, "")
    lines = result.out.splitlines()
    # in_process decodes the single byte 0xE9 to this surrogate
    assert lines[0] == "caf\udce9.835: INVALID"
    assert lines[-1].startswith("last.835: valid \u2014 ")


@pytest.mark.parametrize(
    "command,argv",
    [*WRITERS.items(), ("x12sdk-validate", ["first.835", "last.835"])],
    ids=[*WRITERS, "x12sdk-validate"],
)
def test_an_output_that_replaces_characters_is_left_to_do_so(work, command, argv):
    plain = in_process(command, *argv)
    assert (plain.code, plain.err) == (0, "")
    assert not plain.out.isascii()
    result = in_process(command, *argv, PYTHONIOENCODING="ascii:replace")
    assert result == (0, plain.out.encode("ascii", "replace").decode(), "")


@pytest.mark.parametrize("read", [segments, models])
def test_a_path_object_is_still_read(work, read):
    assert read(work / "first.835") == read("first.835")
