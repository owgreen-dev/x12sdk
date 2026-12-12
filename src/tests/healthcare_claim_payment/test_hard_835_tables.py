"""
test_hard_835_tables.py

The row table built from an 835 (`x12sdk.tables`) keeps amounts exact and
signed, loses no payment, and does not read an identifier that is not a
member id as one. Whether claim-level adjustments are repeated on each line
row, and whether provider-level adjustments get columns, are design
questions and are not asserted here.
"""

import io
from decimal import Decimal

import pytest

from x12sdk.generate import generate_835
from x12sdk.tables import read_lines, write_csv

from .hard_835_support import PATIENT, claim, parse, remittance, segment


def test_amounts_stay_exact_decimals_and_sum_without_error():
    """Two 0.1 adjustments on one line total exactly 0.20, not 0.2000000000000000x."""
    lines = [["SVC*HC:99213*0.30*0.10", "CAS*CO*45*0.1**3*0.1"]]
    (row,) = read_lines(remittance("0.10", [claim("0.30", "0.10", lines=lines)]))
    assert row["co_amount"] == Decimal("0.20")
    assert isinstance(row["co_amount"], Decimal)
    assert row["line_paid"] == Decimal("0.10")


def test_a_reversal_row_keeps_negative_amounts():
    # the reversal's adjustments sit on its line, so the line balances too
    lines = [["SVC*HC:99213*-150.00*-100.00", "CAS*CO*45*-20.00", "CAS*PR*1*-30.00"]]
    text = remittance(
        "-100.00",
        [claim("-150.00", "-100.00", "-30.00", lines=lines, status="22")],
    )
    (row,) = read_lines(text)
    assert row["payment_amount"] == Decimal("-100.00")
    assert row["claim_charge"] == Decimal("-150.00")
    assert row["claim_paid"] == Decimal("-100.00")
    assert row["claim_patient_responsibility"] == Decimal("-30.00")
    assert row["line_paid"] == Decimal("-100.00")


@pytest.mark.parametrize(
    "amount", ["0", "-5.25", "1234567890123456.78", "10.123456789"]
)
def test_the_csv_carries_each_amount_as_a_plain_exact_number(amount):
    """The guide says amounts are plain numbers in the CSV: no exponent, no rounding."""
    out = io.StringIO()
    write_csv(remittance(amount, [claim(amount, amount)]), out)
    cells = out.getvalue().splitlines()[1].split(",")
    assert amount in cells


def test_a_claim_without_line_detail_still_reports_its_adjustment_amounts():
    """
    The row for a claim with no service lines is the only row the claim gets.
    Its claim-level adjustments are totalled by group in that row, as a line's
    are in a line row, rather than appearing only as codes with no amount.
    """
    cas = ["CAS*CO*45*20.00", "CAS*PR*1*30.00"]
    (row,) = read_lines(
        remittance("100.00", [claim("150.00", "100.00", "30.00", cas=cas)])
    )
    assert row["claim_adjustment_codes"] == "CO-45;PR-1"
    assert row["co_amount"] == Decimal("20.00")
    assert row["pr_amount"] == Decimal("30.00")


def test_a_line_row_reports_its_own_adjustments_as_a_control():
    """Control: the same totals are reported for a line's own adjustments."""
    lines = [["SVC*HC:99213*150.00*100.00", "CAS*CO*45*20.00", "CAS*PR*1*30.00"]]
    (row,) = read_lines(
        remittance("100.00", [claim("150.00", "100.00", "30.00", lines=lines)])
    )
    assert row["co_amount"] == Decimal("20.00")
    assert row["pr_amount"] == Decimal("30.00")


def test_member_id_is_the_member_identifier_not_any_identifier():
    """
    Fails without the fix (the other identifier came back as the member id).
    NM108 qualifies NM109. A patient identified by a qualifier other than the
    member identifier (here the social security number qualifier, with an
    invented value) has no member id, and the other identifier is not
    reported under that name.
    """
    patient = PATIENT.replace("MI*M123", "34*123456789")
    (row,) = read_lines(
        remittance("100.00", [claim("100.00", "100.00", patient=patient)])
    )
    assert row["member_id"] is None


def test_member_id_reads_the_member_identifier_as_a_control():
    (row,) = read_lines(remittance("100.00", [claim("100.00", "100.00")]))
    assert row["member_id"] == "M123"


@pytest.mark.parametrize("seed", range(6))
@pytest.mark.parametrize("adjustments", [None, 6])
def test_a_generated_payment_total_is_claims_less_provider_adjustments(
    seed, adjustments
):
    """
    The generator documents BPR02 as claim payments less the PLB amounts. A
    generated file parses (every model check passes) and satisfies that, and
    the table reports the same payment total on every row.
    """
    text = generate_835(seed=seed, claims=4, provider_adjustments=adjustments)
    model = parse(text)
    paid = sum((c.paid for c in model.claims()), Decimal("0.00"))
    withheld = Decimal("0.00")
    for plb in model.footer.plb_segment or []:
        for n in range(1, 7):
            amount = getattr(plb, f"provider_adjustment_amount_{n}")
            withheld += amount or Decimal("0.00")
    assert (
        model.header.bpr_segment.total_actual_provider_payment_amount == paid - withheld
    )
    rows = read_lines(text)
    assert {row["payment_amount"] for row in rows} == {paid - withheld}
    assert segment(model.x12(use_new_lines=False), "BPR")[2] == format(
        paid - withheld, "f"
    )


def test_a_claim_with_lines_is_not_double_counted_by_the_lineless_merge():
    """
    Control on the current fixer code (passes there; guards the lineless-claim
    change). A claim with service lines and its own claim-level CAS yields one
    row per line, and the group columns total only what the lines carry: the
    claim-level 20.00 and 30.00 appear in no row, and are not added to each.
    """
    cas = ["CAS*CO*45*20.00", "CAS*PR*1*30.00"]
    lines = [
        # each line: 100 less 8 is 92; the claim: 184 less the claim-level 50
        ["SVC*HC:99213*100.00*92.00", "CAS*CO*45*5.00", "CAS*PR*1*3.00"],
        ["SVC*HC:99214*100.00*92.00", "CAS*CO*45*5.00", "CAS*PR*1*3.00"],
    ]
    text = remittance(
        "134.00", [claim("200.00", "134.00", "36.00", cas=cas, lines=lines)]
    )
    rows = read_lines(text)
    assert len(rows) == 2
    assert sum(r["co_amount"] for r in rows) == Decimal("10.00")
    assert sum(r["pr_amount"] for r in rows) == Decimal("6.00")
    assert all(r["claim_adjustment_codes"] == "CO-45;PR-1" for r in rows)
