"""
A file the parser cannot place a segment in must come back from ``check`` as an
invalid result with a readable problem, and from the command line as exit code
1 with the problem printed, not as an exception or a traceback.

The inputs are inline 271 bodies built with the helpers of the eligibility
repeat tests; every one makes the reader raise ``X12ParseException`` from
segment placement.
"""

import pytest

from x12sdk.io import X12ModelReader
from x12sdk.parsing import X12ParseException
from x12sdk.validation import CheckResult, check, main

from .eligibility.test_repeats_eligibility import EB, SUBSCRIBER, build, members

SUBSCRIBER_HL = [s.format("0") for s in SUBSCRIBER]

# Each body makes the reader raise X12ParseException ("Could not place EB ...").
UNPLACEABLE = {
    "hl_with_missing_parent": ["HL*9*8*22*0", EB],
    "eb_before_any_subscriber_hl": [EB] + SUBSCRIBER_HL,
    "hl_with_unknown_level_code": ["HL*3*2*99*0", EB],
}
CASES = pytest.mark.parametrize(
    "body", list(UNPLACEABLE.values()), ids=list(UNPLACEABLE)
)


def text_of(body: list) -> str:
    return build("271", body)[0]


@CASES
def test_reader_raises_parse_exception_for_the_input(body):
    with pytest.raises(X12ParseException, match="Could not place"):
        with X12ModelReader(text_of(body)) as reader:
            list(reader.models())


@CASES
def test_check_reports_a_parse_exception_as_a_problem(body):
    result = check(text_of(body))
    assert isinstance(result, CheckResult)
    assert result.valid is False
    assert any("Could not place" in p.message for p in result.problems)


@CASES
def test_command_prints_the_problem_without_a_traceback(body, tmp_path, capsys):
    path = tmp_path / "bad.edi"
    path.write_text(text_of(body))
    code = main([str(path)])
    captured = capsys.readouterr()
    assert code == 1
    assert "INVALID" in captured.out
    assert "Could not place" in captured.out


def test_control_valid_file_is_still_valid():
    result = check(text_of(members("C", [EB], [])))
    assert result.valid is True
    assert result.problems == []


def test_control_wrong_se_count_is_still_invalid():
    text = text_of(members("C", [EB], []))
    assert "SE*" in text
    bad = text.replace("SE*", "SE*9", 1)
    result = check(bad)
    assert result.valid is False
    assert result.problems


# The MCP tools return an error-shaped result for a bad file; they must do so
# for a file the parser cannot place a segment in, instead of raising.


def _mcp():
    pytest.importorskip("mcp")
    from x12sdk import mcp_server

    return mcp_server


@CASES
def test_mcp_validate_x12_reports_a_parse_exception(body):
    result = _mcp().validate_x12(text_of(body))
    assert result["valid"] is False
    assert result["transactions"] == []
    assert any("Could not place" in e["message"] for e in result["errors"])


@CASES
def test_mcp_parse_x12_reports_a_parse_exception(body):
    result = _mcp().parse_x12(text_of(body))
    assert result["transactions"] == []
    assert any("Could not place" in e["message"] for e in result["errors"])


@CASES
def test_mcp_list_claims_reports_a_parse_exception(body):
    result = _mcp().list_claims(text_of(body))
    assert result["claims"] == []
    assert any("Could not place" in e["message"] for e in result["errors"])


def test_mcp_control_tools_still_work_on_a_valid_271():
    text = text_of(members("C", [EB], []))
    mcp_server = _mcp()
    validated = mcp_server.validate_x12(text)
    assert validated["valid"] is True
    assert validated["errors"] == []
    parsed = mcp_server.parse_x12(text)
    assert len(parsed["transactions"]) == 1
    assert parsed["errors"] == []
    listed = mcp_server.list_claims(text)
    assert listed["claims"] == []
    assert listed["errors"] == [{"location": "", "message": "271 carries no claims"}]
