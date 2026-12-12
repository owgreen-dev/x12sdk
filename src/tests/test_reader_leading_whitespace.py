"""
X12 text that starts with whitespace.

Pinned here:
- X12SegmentReader and X12ModelReader accept a string whose first
  non-whitespace text is an ISA segment, and read it as they read the same
  string without that whitespace, with allow_paths True and False;
- file paths, names that are not files, strings that are not X12, empty and
  blank strings, and inputs that are not strings behave as before.

Whether a file whose first characters are whitespace is read is not pinned.

Inputs are built inline, generated, or read from the sample files.
"""

import io
import os

import pytest

from tests.support import resources_directory
from x12sdk.generate import generate_835
from x12sdk.io import X12ModelReader, X12SegmentReader
from x12sdk.validation import check

LEADING = [
    pytest.param("\n", id="lf"),
    pytest.param("\r\n", id="crlf"),
    pytest.param(" ", id="space"),
    pytest.param("    ", id="spaces"),
    pytest.param("\t", id="tab"),
    pytest.param("\n\n\n", id="blank-lines"),
    pytest.param(" \r\n\t\r\n \n", id="mixed"),
    # longer than the fixed-width ISA segment
    pytest.param(" \n" * 100, id="longer-than-isa"),
]

SAMPLES = [
    "270_005010X279A1/subscriber-health-benefit-check.270",
    "835_005010X221A1",
    "837_004010X098A1",
]


def sample_text(name: str) -> str:
    """The text of a sample file, or of the first file in a sample directory."""
    path = os.path.join(resources_directory, name)
    if os.path.isdir(path):
        path = os.path.join(path, sorted(os.listdir(path))[0])
    with open(path) as f:
        return f.read()


def read_segments(x12_input, **kwargs):
    with X12SegmentReader(x12_input, **kwargs) as reader:
        delimiters = reader.delimiters.model_dump()
        return delimiters, list(reader.segments())


def read_models(x12_input, **kwargs):
    with X12ModelReader(x12_input, **kwargs) as reader:
        return [model.model_dump() for model in reader.models()]


@pytest.fixture
def x12_text() -> str:
    return generate_835(seed=1, claims=2)


@pytest.fixture(params=[True, False], ids=["paths", "no-paths"])
def allow_paths(request) -> bool:
    return request.param


# Leading whitespace is ignored


@pytest.mark.parametrize("leading", LEADING)
def test_segment_reader_ignores_leading_whitespace(x12_text, leading, allow_paths):
    expected = read_segments(x12_text, allow_paths=allow_paths)

    assert read_segments(leading + x12_text, allow_paths=allow_paths) == expected


@pytest.mark.parametrize("leading", LEADING)
def test_model_reader_ignores_leading_whitespace(x12_text, leading, allow_paths):
    expected = read_models(x12_text, allow_paths=allow_paths)
    assert len(expected) == 1

    assert read_models(leading + x12_text, allow_paths=allow_paths) == expected


@pytest.mark.parametrize("reader", [read_segments, read_models])
def test_default_arguments_ignore_leading_whitespace(x12_text, reader):
    assert reader("\r\n" + x12_text) == reader(x12_text)


@pytest.mark.parametrize("name", SAMPLES)
def test_samples_read_the_same_with_leading_whitespace(name, allow_paths):
    text = sample_text(name)
    expected = read_models(text, allow_paths=allow_paths, output_delimiters=True)
    assert expected

    actual = read_models("\n  " + text, allow_paths=allow_paths, output_delimiters=True)

    assert actual == expected


def test_newline_segment_terminator_with_leading_blank_lines(x12_text, allow_paths):
    text = x12_text.replace("~\n", "\n").rstrip("~\n") + "\n"
    assert text[105] == "\n"
    expected = read_models(text, allow_paths=allow_paths)

    assert read_models("\n\n" + text, allow_paths=allow_paths) == expected


@pytest.mark.parametrize("reader", [read_segments, read_models])
def test_short_isa_after_whitespace_is_explained(reader, allow_paths):
    with pytest.raises(ValueError, match="ISA segment is incomplete"):
        reader("\n ISA*00*", allow_paths=allow_paths)


# Positive controls: behaviour that is already right and must stay


@pytest.mark.parametrize("leading", LEADING)
def test_check_accepts_leading_whitespace(x12_text, leading, allow_paths):
    assert check(leading + x12_text, allow_paths=allow_paths).valid


@pytest.mark.parametrize("as_type", [str, lambda path: path], ids=["str", "Path"])
def test_a_file_path_is_still_read(tmp_path, x12_text, as_type):
    path = tmp_path / "sample.835"
    path.write_text(x12_text)

    assert read_models(as_type(path)) == read_models(x12_text)


@pytest.mark.parametrize("name", [" sample.835", "\nsample.835", "  ISA.835"])
def test_a_file_name_starting_with_whitespace_is_still_a_path(
    tmp_path, monkeypatch, x12_text, name
):
    (tmp_path / name).write_text(x12_text)
    monkeypatch.chdir(tmp_path)

    assert read_models(name) == read_models(x12_text)


@pytest.mark.parametrize("reader", [read_segments, read_models])
@pytest.mark.parametrize("leading", ["", "\n", "  "])
def test_a_path_is_not_read_when_paths_are_refused(tmp_path, x12_text, reader, leading):
    path = tmp_path / "sample.835"
    path.write_text(x12_text)

    for value in (leading + str(path), path):
        with pytest.raises(ValueError) as caught:
            reader(value, allow_paths=False)
        assert type(caught.value) is ValueError


@pytest.mark.parametrize("reader", [read_segments, read_models])
@pytest.mark.parametrize("leading", [" ", "\n", "\t"])
def test_whitespace_before_a_file_path_is_not_removed(
    tmp_path, x12_text, reader, leading
):
    path = tmp_path / "sample.835"
    path.write_text(x12_text)

    with pytest.raises(ValueError) as caught:
        reader(leading + str(path))
    assert type(caught.value) is ValueError


@pytest.mark.parametrize("reader", [read_segments, read_models])
@pytest.mark.parametrize(
    "value",
    [
        "",
        " ",
        "\n",
        " \r\n\t\n",
        " " * 200,
        "not x12",
        "\n not x12",
        "no-such-file.835",
        "\n no-such-file.835",
        "FOO*00*~",
        "\nFOO*00*~",
        "\n isa*00*~",
        "\nGS*HP*SENDER*RECEIVER~\nISA*00*~",
    ],
)
def test_other_strings_are_still_refused(
    tmp_path, monkeypatch, reader, value, allow_paths
):
    monkeypatch.chdir(tmp_path)

    with pytest.raises(ValueError) as caught:
        reader(value, allow_paths=allow_paths)
    assert type(caught.value) is ValueError


@pytest.mark.parametrize("reader", [read_segments, read_models])
@pytest.mark.parametrize(
    "value",
    [
        None,
        0,
        42,
        b"\nISA*00*~",
        bytearray(b"ISA*00*~"),
        ["\nISA*00*~"],
        io.StringIO("\nISA*00*~"),
    ],
    ids=["None", "zero", "int", "bytes", "bytearray", "list", "stream"],
)
def test_inputs_that_are_not_strings_are_still_refused(reader, value, allow_paths):
    with pytest.raises(ValueError) as caught:
        reader(value, allow_paths=allow_paths)
    assert type(caught.value) is ValueError
