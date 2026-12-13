"""
Lenient reading: one bad claim no longer costs the whole file.

Pinned here:
- strict stays the default and raises, as before;
- with strict=False an 835 keeps every valid claim, and each claim left out
  is reported with its CLP01, location and rule; the payment total that can
  no longer balance is reported once;
- a failed transaction is skipped and the next one still read;
- envelope problems are never read leniently, and a claim (or the rest of
  the transaction) that would lose a segment is left out, never shortened;
- strict=False requires an errors list, so nothing is dropped unseen;
- a clean file gives the same rows either way, with no errors;
- the CLI writes the valid rows with --lenient (exit 1, problems on stderr)
  and prints a clean problem list, not a traceback, without it (exit 2).

Every input is generated, edited inline.
"""

import io
from typing import List

import pytest

from x12sdk import generate
from x12sdk.io import TransactionFailure, X12ModelReader
from x12sdk.parsing import X12ParseException
from x12sdk.tables import RowError, main, read_lines, write_csv


def segments_of(x12: str) -> List[str]:
    return [s.strip() for s in x12.split("~") if s.strip()]


def join(parts: List[str]) -> str:
    return "~\n".join(parts) + "~\n"


def unbalanced(claim: int = 2, claims: int = 5) -> str:
    """An 835 whose nth claim's paid amount no longer balances."""
    parts = segments_of(generate.generate_835(seed=1, claims=claims))
    i = [k for k, s in enumerate(parts) if s.startswith("CLP*")][claim]
    fields = parts[i].split("*")
    fields[4] = str(round(float(fields[4]) + 1, 2))
    parts[i] = "*".join(fields)
    return join(parts)


def claim_numbers(rows) -> List[str]:
    return sorted({row["patient_control_number"] for row in rows})


def test_strict_is_the_default_and_raises():
    with pytest.raises(ValueError):
        read_lines(unbalanced(), allow_paths=False)


def test_lenient_keeps_every_valid_claim():
    clean = read_lines(generate.generate_835(seed=1, claims=5), allow_paths=False)
    errors: List[RowError] = []
    rows = read_lines(unbalanced(), allow_paths=False, strict=False, errors=errors)
    bad = sorted(
        {r["patient_control_number"] for r in clean}
        - {r["patient_control_number"] for r in rows}
    )
    assert len(bad) == 1
    assert len(claim_numbers(rows)) == 4
    (claim_error,) = [e for e in errors if e.claim]
    assert claim_error.claim == bad[0]
    assert claim_error.location.startswith("loop_2000.0.loop_2100.2")
    assert "balance the claim" in claim_error.message
    assert claim_error.transaction == 1
    (payment,) = [e for e in errors if e.location == "header.bpr_segment"]
    assert "BPR02" in payment.message


def test_lenient_on_a_clean_file_matches_strict():
    text = generate.generate_835(seed=2, claims=4)
    errors: List[RowError] = []
    assert read_lines(text, allow_paths=False, strict=False, errors=errors) == (
        read_lines(text, allow_paths=False)
    )
    assert errors == []


def test_lenient_needs_an_errors_list():
    with pytest.raises(ValueError, match="errors="):
        read_lines(unbalanced(), allow_paths=False, strict=False)


def two_transactions(bad_first: bool) -> str:
    """Two 835 sets in one group; the first (or second) one unbalanced."""
    first = segments_of(unbalanced() if bad_first else generate.generate_835(seed=1))
    second = segments_of(generate.generate_835(seed=3, claims=2))
    st = next(i for i, s in enumerate(second) if s.startswith("ST*"))
    se = next(i for i, s in enumerate(second) if s.startswith("SE*"))
    body = [
        s.replace("*0001", "*0002", 1) if s.startswith(("ST*", "SE*")) else s
        for s in second[st : se + 1]
    ]
    ge = next(i for i, s in enumerate(first) if s.startswith("GE*"))
    parts = first[:ge] + body + first[ge:]
    gs06 = next(s for s in parts if s.startswith("GS*")).split("*")[6]
    parts[parts.index(first[ge])] = f"GE*2*{gs06}"
    return join(parts)


def test_a_failed_transaction_is_skipped_and_the_next_read():
    text = two_transactions(bad_first=True)
    # break the first set beyond recovery: an unknown segment inside it
    text = text.replace("BPR*", "ZZZ*", 1)
    errors: List[RowError] = []
    rows = read_lines(text, allow_paths=False, strict=False, errors=errors)
    assert rows and {r["transaction_control_number"] for r in rows} == {"0002"}
    assert errors and all(e.transaction == 1 for e in errors)


def test_lenient_models_report_failures():
    with X12ModelReader(two_transactions(bad_first=True), allow_paths=False) as r:
        items = list(r.lenient_models())
    assert isinstance(items[0], TransactionFailure)
    assert items[0].index == 1 and items[0].control_number == "0001"
    assert items[0].data is not None
    assert not isinstance(items[1], TransactionFailure)


def test_envelope_problems_still_raise():
    text = unbalanced().replace("GE*1*", "GE*7*", 1)
    with pytest.raises(X12ParseException, match="GE01"):
        read_lines(text, allow_paths=False, strict=False, errors=[])


def test_a_claim_that_would_lose_a_segment_is_left_out():
    clean = generate.generate_835(seed=1, claims=5)
    parts = segments_of(clean)
    i = [k for k, s in enumerate(parts) if s.startswith("CLP*")][1]
    stray_claim = parts[i].split("*")[1]
    parts.insert(i + 1, "SV1*HC:99213*10*UN*1***1")  # an 837 line: no place here
    errors: List[RowError] = []
    rows = read_lines(join(parts), allow_paths=False, strict=False, errors=errors)
    kept = claim_numbers(rows)
    assert stray_claim not in kept
    assert len(kept) == 4
    (lost,) = [e for e in errors if e.claim == stray_claim]
    assert "could not be placed" in lost.message


def test_a_lost_segment_outside_the_claims_recovers_nothing():
    parts = segments_of(generate.generate_835(seed=1, claims=3))
    i = next(i for i, s in enumerate(parts) if s.startswith("TRN*"))
    parts.insert(i + 1, "SV1*HC:99213*10*UN*1***1")
    errors: List[RowError] = []
    rows = read_lines(join(parts), allow_paths=False, strict=False, errors=errors)
    assert rows == []
    assert any("could not be placed" in e.message for e in errors)


def test_write_csv_lenient():
    out = io.StringIO()
    errors: List[RowError] = []
    count = write_csv(unbalanced(), out, allow_paths=False, strict=False, errors=errors)
    assert count == len(out.getvalue().splitlines()) - 1 > 0
    assert errors


def test_cli_lenient_and_strict(tmp_path, capsys):
    path = tmp_path / "bad.835"
    path.write_text(unbalanced())
    assert main([str(path), "--lenient"]) == 1
    captured = capsys.readouterr()
    assert captured.out.count("\n") > 1
    assert "left out" in captured.err
    assert "pydantic" not in captured.err.lower()

    assert main([str(path)]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "could not be read" in captured.err
    assert "--lenient" in captured.err
    assert "pydantic" not in captured.err.lower()
    assert "Traceback" not in captured.err
