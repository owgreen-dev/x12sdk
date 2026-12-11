"""
test_untrusted_input.py

The protections for X12 that comes from someone else: it cannot make the
library read files, hang, overflow, inject segments on write, or put its
content into error messages and logs.
"""

import io
import logging
import os
import re
import time

import pytest
from pydantic import ValidationError

from x12sdk.generate import generate_270, generate_277, generate_835, generate_837p
from x12sdk.io import X12ModelReader
from x12sdk.matching import match_rows
from x12sdk.models import X12Delimiters
from x12sdk.support import is_x12_file
from x12sdk.tables import read_lines, write_csv
from x12sdk.v5010.segments import Nm1Segment
from x12sdk.validation import check

MARK = "PHIMARKER"


@pytest.fixture
def x12_file(tmp_path):
    path = tmp_path / "secret.835"
    path.write_text(generate_835(seed=1, claims=1))
    return str(path)


# --- file paths ------------------------------------------------------------------


def test_the_reader_reads_a_path_only_when_allowed(x12_file):
    with X12ModelReader(x12_file) as reader:
        assert len(list(reader.models())) == 1
    with pytest.raises(ValueError, match="file paths are not read"):
        with X12ModelReader(x12_file, allow_paths=False) as reader:
            list(reader.models())


def test_text_still_reads_when_paths_are_refused():
    with X12ModelReader(generate_835(seed=1, claims=1), allow_paths=False) as reader:
        assert len(list(reader.models())) == 1


def test_high_level_functions_refuse_paths_when_asked(x12_file):
    with pytest.raises(ValueError, match="file paths are not read"):
        read_lines(x12_file, allow_paths=False)
    with pytest.raises(ValueError, match="file paths are not read"):
        write_csv(x12_file, io.StringIO(), allow_paths=False)
    with pytest.raises(ValueError, match="file paths are not read"):
        list(match_rows(x12_file, x12_file, allow_paths=False))
    assert len(read_lines(x12_file)) > 0  # the default is unchanged


def test_check_does_not_reveal_whether_a_path_exists(x12_file, tmp_path):
    existing = check(x12_file, allow_paths=False)
    missing = check(str(tmp_path / "nope.835"), allow_paths=False)
    assert not existing.valid and not missing.valid
    assert existing.problems == missing.problems


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs named pipes")
def test_a_named_pipe_is_not_opened(tmp_path):
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    started = time.monotonic()
    assert is_x12_file(str(pipe)) is False  # opening it would block forever
    assert time.monotonic() - started < 2


# --- numbers -----------------------------------------------------------------------


def _with_claim_charge(value):
    text = generate_835(seed=1, claims=1)
    return re.sub(
        r"(CLP\*[^*]*\*[^*]*\*)[0-9.]+", lambda m: m.group(1) + value, text, count=1
    )


@pytest.mark.parametrize(
    "value", ["1E+999999999", "1e5", "+5", "NaN", "Infinity", "9" * 19]
)
def test_a_decimal_x12_does_not_allow_is_a_validation_error(value):
    with pytest.raises(ValidationError):
        with X12ModelReader(_with_claim_charge(value)) as reader:
            list(reader.models())


# --- writing -------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["SMITH~NM1*PR*2*EVIL", "SMITH*EXTRA"])
def test_a_value_cannot_inject_segments_or_elements(value):
    segment = Nm1Segment(
        segment_name="NM1",
        entity_identifier_code="QC",
        entity_type_qualifier="1",
        name_last_or_organization_name=value,
    )
    with pytest.raises(ValueError, match="delimiter") as raised:
        segment.x12()
    assert value not in str(raised.value)


def test_an_edited_parsed_model_cannot_inject_on_write():
    with X12ModelReader(generate_837p(seed=1, claims=1)) as reader:
        (model,) = list(reader.models())
    subscriber = model.loop_2000a[0].loop_2000b[0].loop_2010ba.nm1_segment
    subscriber.name_last_or_organization_name = "DOE~CLM*X*99999"
    with pytest.raises(ValueError, match="delimiter"):
        model.x12()


def test_ordinary_files_still_round_trip():
    for text in (generate_835(seed=3, claims=4), generate_837p(seed=3, claims=4)):
        with X12ModelReader(text) as reader:
            (model,) = list(reader.models())
        assert model.x12().replace("\n", "") in text.replace("\n", "")


@pytest.mark.parametrize(
    "delimiters",
    [
        {"element_separator": "*", "segment_terminator": "*"},
        {"element_separator": "A"},
        {"component_separator": "1"},
        {"segment_terminator": " "},
    ],
)
def test_delimiters_must_differ_and_not_be_data(delimiters):
    with pytest.raises(ValidationError):
        X12Delimiters(**delimiters)


def test_a_4010_repetition_position_letter_is_still_allowed():
    X12Delimiters(repetition_separator="U")


# --- error messages and logs -----------------------------------------------------------


@pytest.mark.parametrize("kind", ["835", "837p", "270", "834"])
def test_a_validation_error_does_not_quote_the_file(kind):
    """Every element of each segment in turn is replaced by a marker."""
    from x12sdk import generate

    make = getattr(generate, f"generate_{kind}")
    text = make(seed=1, claims=2) if kind in ("835", "837p") else make(seed=1)
    segments = text.split("~")
    rejected = 0
    for index in range(3, len(segments) - 3):
        parts = segments[index].split("*")
        if len(parts) < 2:
            continue
        marked = [parts[0]] + [f"{MARK}{n}" for n in range(1, len(parts))]
        variant = "~".join(
            segments[:index] + ["*".join(marked)] + segments[index + 1 :]
        )
        try:
            with X12ModelReader(variant) as reader:
                list(reader.models())
        except ValidationError as error:
            rejected += 1
            assert MARK not in str(error)
        except Exception:
            pass  # other errors are covered by test_hard_d_malformed_input
    assert rejected > 0


def test_an_unsupported_segment_is_logged_without_its_content(caplog):
    text = generate_835(seed=1, claims=1).replace("~", f"~{MARK} WITH CONTENT~", 3)
    text = text.replace(f"~{MARK} WITH CONTENT~", "~", 2)
    with caplog.at_level(logging.DEBUG):
        try:
            with X12ModelReader(text) as reader:
                list(reader.models())
        except Exception as error:  # the file is malformed; only the log matters here
            assert MARK not in str(error)
    assert MARK not in caplog.text


# --- the MCP server ------------------------------------------------------------------


def test_the_mcp_generators_are_bounded():
    pytest.importorskip("mcp")
    from x12sdk.mcp_server import MAX_GENERATED, generate_claim_pair, generate_x12

    with pytest.raises(ValueError, match="at most"):
        generate_x12("835", count=MAX_GENERATED + 1)
    with pytest.raises(ValueError, match="at most"):
        generate_claim_pair(claims=10**8)
    assert generate_claim_pair(claims=2)["claim"].startswith("ISA")


# --- what the file can make the library import ------------------------------------------


@pytest.mark.parametrize(
    "st01", ["835.parsing", "x12_835", "../os", "835_005010X221A1.loops", "PHIMARKER"]
)
def test_the_file_cannot_choose_what_is_imported(st01):
    text = generate_835(seed=1, claims=1).replace("ST*835*", f"ST*{st01}*", 1)
    with pytest.raises(KeyError) as raised:
        with X12ModelReader(text) as reader:
            list(reader.models())
    assert st01 not in str(raised.value)
    assert "not a transaction set identifier code" in str(raised.value)


def test_an_unknown_transaction_code_is_reported_as_unsupported():
    text = generate_835(seed=1, claims=1).replace("ST*835*", "ST*999*", 1)
    with pytest.raises(KeyError, match="Transaction set 999 .* is not supported"):
        with X12ModelReader(text) as reader:
            list(reader.models())


# --- digits are ASCII digits ---------------------------------------------------------
# Python's \d also matches Arabic-Indic, full-width and other digits (found by
# jcc004 in #52), so every check that lets a value through as "a number" or
# "an identifier" uses [0-9].

ARABIC_INDIC_835 = "٨٣٥"  # "835" in Arabic-Indic digits


def test_a_transaction_code_in_other_digits_is_not_a_code():
    text = generate_835(seed=1, claims=1).replace(
        "ST*835*", f"ST*{ARABIC_INDIC_835}*", 1
    )
    with pytest.raises(KeyError, match="not a transaction set identifier code"):
        with X12ModelReader(text) as reader:
            list(reader.models())


@pytest.mark.parametrize("value", ["-٣", "+１"])
def test_a_formula_prefix_with_other_digits_is_still_escaped(value):
    from x12sdk.tables import spreadsheet_safe

    assert spreadsheet_safe(value) == "'" + value


def test_a_version_in_other_digits_is_not_quoted():
    from x12sdk.support import get_latest_implementation_version

    with pytest.raises(KeyError) as raised:
        get_latest_implementation_version("00٥٠١٠")
    assert "٥" not in str(raised.value)


# --- one element at a time ------------------------------------------------

# An eight-digit marker reaches the date checks (an impossible date), which a
# longer marker never does; the word marker reaches everything else.
ELEMENT_MARKERS = ["19841399", "ZZMARKERZZ"]


@pytest.mark.parametrize("marker", ELEMENT_MARKERS)
@pytest.mark.parametrize(
    "make",
    [
        lambda: generate_837p(seed=5, claims=1),
        lambda: generate_835(seed=5, claims=1),
        lambda: generate_270(seed=5, members=1),
        lambda: generate_277(seed=5, patients=1),
    ],
    ids=["837p", "835", "270", "277"],
)
def test_no_single_element_is_quoted_in_problems(make, marker):
    """Each element of each transaction segment replaced alone, never quoted back."""
    segments = [s for s in make().split("~\n") if s]
    start = next(i for i, s in enumerate(segments) if s.startswith("ST*"))
    end = next(i for i, s in enumerate(segments) if s.startswith("SE*"))
    for index in range(start, end + 1):
        elements = segments[index].split("*")
        for position in range(1, len(elements)):
            changed = list(elements)
            changed[position] = marker
            x12 = "~\n".join(
                segments[:index] + ["*".join(changed)] + segments[index + 1 :]
            )
            try:
                result = check(x12 + "~\n", allow_paths=False)
            except Exception as error:  # pragma: no cover - reported below
                pytest.fail(f"{type(error).__name__} escaped check()")
            # HL numbers and SE01 are counters, shown when they are plain
            # numbers so a message can say which level or count is wrong.
            structural = segments[index].startswith(("HL*", "SE*")) and position <= 2
            for problem in result.problems:
                if structural and marker.isdigit():
                    continue
                assert marker not in problem.message, (segments[index][:3], position)
                assert marker not in problem.location


def test_importing_x12sdk_does_not_load_a_dotenv(tmp_path):
    """A .env next to the caller is not read into the environment."""
    import subprocess
    import sys

    (tmp_path / ".env").write_text("X12SDK_DOTENV_PROBE=loaded\n")
    probe = "import os, x12sdk; print(os.environ.get('X12SDK_DOTENV_PROBE', 'absent'))"
    result = subprocess.run(
        [sys.executable, "-c", probe],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.strip() == "absent"


def test_mcp_input_is_capped_and_paths_are_not_probed(tmp_path, monkeypatch):
    from x12sdk import mcp_server

    too_big = "ISA" + "*" * mcp_server.MAX_INPUT_CHARS
    assert not mcp_server.validate_x12(too_big)["valid"]

    # a directory whose name starts with ISA: the answer is the same whether
    # the path exists or not
    (tmp_path / "ISAx").mkdir()
    (tmp_path / "ISAx" / "real.835").write_text("x")
    monkeypatch.chdir(tmp_path)
    answers = {
        str(mcp_server.validate_x12(path)) for path in ("ISAx/real.835", "ISAx/none")
    }
    assert len(answers) == 1


@pytest.mark.parametrize("rate", [-0.1, 1.5, float("nan"), float("inf"), True])
def test_mcp_rates_must_be_shares(rate):
    from x12sdk.mcp_server import generate_claim_pair, generate_x12

    with pytest.raises(ValueError, match="from 0 to 1"):
        generate_claim_pair(claims=1, denial_rate=rate)
    with pytest.raises(ValueError, match="from 0 to 1"):
        generate_x12("837p", count=1, dependent_rate=rate)


def test_a_parse_errors_cause_does_not_quote_the_file():
    """The cause keeps its type but not a message that repeats file content."""
    import traceback

    from x12sdk.parsing import X12ParseException

    marker = "ZZCAUSEMKZ"  # within HL02's twelve characters
    text = generate_277(seed=1, patients=1)
    # a subscriber naming no provider reaches the 277 parser's LookupError
    changed = text.replace("HL*4*3*22", f"HL*4*{marker}*22", 1)
    assert changed != text
    with pytest.raises(X12ParseException) as caught:
        with X12ModelReader(changed, allow_paths=False) as reader:
            list(reader.models())
    cause = caught.value.__cause__
    assert cause is not None
    assert marker not in str(cause)
    rendered = "".join(traceback.format_exception(caught.value))
    assert marker not in rendered
