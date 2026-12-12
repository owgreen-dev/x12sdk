"""
test_hard_835_money.py

Monetary amounts in the 835 keep their exact value and sign through parse and
serialise, the claim balance is exact, and the optional provider-level
adjustment segment and zero amounts are accepted as the rules allow.

Since 3.3.0 the 835 also balances its service lines (SVC02 less CAS is
SVC03), each claim against its lines, and the payment total (BPR02 is the
claim payments less PLB); the samples here are built to balance.
"""

import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

from x12sdk.encoding import X12JsonEncoder
from x12sdk.matching import match_claims

from .hard_835_support import claim, parse, remittance, segment

BAD_FORMS = ["1_000", "1E3", "+5"]
GOOD_FORMS = [".5", "1.", "-.5", "0", "007", "-1"]


def _with_amount(field: str, amount: str) -> str:
    """
    A balanced remittance whose BPR02, CLP03/04, SVC02/03 or PLB04 is
    `amount`; the other amounts are chosen so every balance holds.
    """
    if field == "bpr":
        return remittance(amount, [claim(amount, amount)])
    if field == "clp":
        return remittance(None, [claim(amount, amount)])
    if field == "svc":
        line = [f"SVC*HC:99213*{amount}*{amount}"]
        return remittance(None, [claim(amount, amount, lines=[line])])
    footer = [f"PLB*1234567893*20261231*WO:ABC*{amount}"]
    return remittance(None, [claim("5", "5")], footer=footer)


def _negated(amount: str) -> str:
    """The amount with the opposite sign, written as plainly as it came."""
    if Decimal(amount) == 0:
        return amount
    return amount[1:] if amount.startswith("-") else "-" + amount


FIELDS = ["bpr", "clp", "svc", "plb"]


# --- value fidelity ----------------------------------------------------------

AMOUNTS = [
    "0",
    "0.00",
    "-5.25",
    "0.001",
    "1.10",
    "100.50",
    "10.123456789",
    "1234567890123.45",
    "1234567890123456.78",
]


@pytest.mark.parametrize("amount", AMOUNTS)
def test_every_amount_field_keeps_its_text_and_value(amount):
    """
    An amount is read as a Decimal with exactly the digits the file carried and
    written back unchanged, in the payment total, the claim, the service line
    and a provider-level adjustment alike. No amount passes through a float.
    """
    line = [f"SVC*HC:99213*{amount}*{amount}"]
    # the second adjustment cancels the first, so BPR02 balances at `amount`
    text = remittance(
        amount,
        [claim(amount, amount, lines=[line])],
        footer=[f"PLB*1234567893*20261231*WO:ABC*{amount}*WO:DEF*{_negated(amount)}"],
    )
    model = parse(text)
    expected = Decimal(amount)
    assert model.header.bpr_segment.total_actual_provider_payment_amount == expected
    clp = model.loop_2000[0].loop_2100[0].clp_segment
    assert clp.claim_payment_amount == expected
    svc = model.loop_2000[0].loop_2100[0].loop_2110[0].svc_segment
    assert svc.line_item_provider_payment_amount == expected
    assert model.footer.plb_segment[0].provider_adjustment_amount_1 == expected

    x12 = model.x12(use_new_lines=False)
    assert segment(x12, "BPR")[2] == amount
    assert segment(x12, "CLP")[3:5] == [amount, amount]
    assert segment(x12, "SVC")[2:4] == [amount, amount]
    assert segment(x12, "PLB")[4] == amount


@pytest.mark.parametrize("amount", ["1_000", "1E3", "+5"])
def test_a_payment_total_that_is_not_a_valid_decimal_number_is_refused(amount):
    """
    An X12 decimal amount is digits with an optional leading minus sign and
    decimal point. Digit separators, exponents and a plus sign are not part of
    it, and accepting them rewrites the text on the way out (`1_000` is
    written back as `1000`).
    """
    with pytest.raises(ValidationError):
        parse(remittance(amount, [claim("1.00", "1.00")]))


def test_a_comma_in_an_amount_is_refused_as_a_control():
    """Control for the test above: other malformed amounts are refused today."""
    with pytest.raises(ValidationError):
        parse(remittance("1,000.00", [claim("1.00", "1.00")]))


# --- zero amounts ------------------------------------------------------------


@pytest.mark.parametrize("zero", ["0", "0.00"])
def test_a_zero_adjustment_amount_is_a_present_amount(zero):
    """
    CAS02 is a required element, and zero is a value: an adjustment whose
    amount is zero is a complete set (reason and amount) and is accepted. The
    balance still has to hold.
    """
    cas = ["CAS*CO*45*30.00", f"CAS*CO*96*{zero}"]
    text = remittance("70.00", [claim("100.00", "70.00", cas=cas)])
    model = parse(text)
    loop = model.loop_2000[0].loop_2100[0]
    assert loop.cas_segment[1].monetary_amount_1 == Decimal(zero)
    assert f"CAS*CO*96*{zero}~" in model.x12(use_new_lines=False)


def test_a_zero_amount_in_a_later_pair_of_one_cas_is_accepted():
    """The same, for the second reason/amount pair of a single CAS."""
    cas = ["CAS*CO*45*30.00**96*0"]
    model = parse(remittance("70.00", [claim("100.00", "70.00", cas=cas)]))
    assert model.loop_2000[0].loop_2100[0].cas_segment[0].monetary_amount_2 == 0


def test_a_nonzero_adjustment_set_is_accepted_as_a_control():
    cas = ["CAS*CO*45*30.00**96*5.00"]
    parse(remittance("65.00", [claim("100.00", "65.00", cas=cas)]))


def test_a_reason_without_an_amount_is_still_refused():
    """The set check stays: a reason code with no amount is incomplete."""
    with pytest.raises(ValidationError):
        parse(remittance("70.00", [claim("100.00", "70.00", cas=["CAS*CO*45"])]))


def test_a_zero_payment_claim_with_full_adjustment_parses():
    """A claim paid nothing (all adjusted away) balances and round-trips."""
    text = remittance("0.00", [claim("100.00", "0.00", cas=["CAS*CO*45*100.00"])])
    model = parse(text)
    assert segment(model.x12(use_new_lines=False), "CLP")[4] == "0.00"


# --- reversals and negative amounts ------------------------------------------


def test_a_reversal_with_negative_amounts_balances_and_round_trips():
    """
    A reversal carries negative charge, payment and adjustments. The claim
    balance (charge less payment equals the adjustments) holds for negative
    numbers exactly as for positive ones, and signs survive serialisation.
    """
    cas = ["CAS*CO*45*-20.00", "CAS*PR*1*-30.00"]
    text = remittance(
        "-100.00",
        [claim("-150.00", "-100.00", "-30.00", cas=cas, status="22")],
    )
    model = parse(text)
    x12 = model.x12(use_new_lines=False)
    assert segment(x12, "BPR")[2] == "-100.00"
    assert segment(x12, "CLP")[3:6] == ["-150.00", "-100.00", "-30.00"]
    assert "CAS*CO*45*-20.00~" in x12
    assert "CAS*PR*1*-30.00~" in x12


def test_a_negative_provider_adjustment_keeps_its_sign():
    footer = ["PLB*1234567893*20261231*L6*-10.50*WO:ABC*25.00"]
    model = parse(remittance("85.50", [claim("100.00", "100.00")], footer=footer))
    x12 = model.x12(use_new_lines=False)
    assert segment(x12, "PLB")[3:7] == ["L6", "-10.50", "WO:ABC", "25.00"]


def test_a_reversal_and_a_repayment_net_to_the_amount_paid():
    """
    Matching sums every payment for a claim number and its docstring says a
    reversal's negative amount nets out: pay 100, reverse 100, pay 80 is 80.
    """
    first = remittance("100.00", [claim("100.00", "100.00")])
    reversal = remittance("-100.00", [claim("-100.00", "-100.00", status="22")])
    repay = remittance("80.00", [claim("100.00", "80.00", cas=["CAS*CO*45*20.00"])])
    (match,) = match_claims([], [first, reversal, repay])
    assert match.paid == Decimal("80.00")


# --- the claim balance -------------------------------------------------------


def test_the_claim_balance_is_exact_decimal_arithmetic():
    """
    0.1 + 0.2 is not 0.3 in binary floating point. A balance of charge 0.30,
    payment 0.00 and adjustments 0.1 and 0.2 holds exactly in decimal.
    """
    cas = ["CAS*CO*45*0.1", "CAS*CO*96*0.2"]
    parse(remittance("0.00", [claim("0.30", "0.00", cas=cas)]))


def test_a_claim_that_does_not_balance_is_refused():
    """Control: charge less payment must equal the adjustments."""
    with pytest.raises(ValidationError, match="balance"):
        parse(remittance("70.00", [claim("100.00", "70.00", cas=["CAS*CO*45*29.99"])]))


def test_a_line_level_adjustment_counts_toward_the_claim_balance():
    """Control: adjustments on service lines balance a claim with none of its own."""
    lines = [["SVC*HC:99213*100.00*70.00", "CAS*CO*45*30.00"]]
    parse(remittance("70.00", [claim("100.00", "70.00", lines=lines)]))
    with pytest.raises(ValidationError, match="balance"):
        bad = [["SVC*HC:99213*100.00*70.00", "CAS*CO*45*29.00"]]
        parse(remittance("70.00", [claim("100.00", "70.00", lines=bad)]))


# --- provider-level adjustments ---------------------------------------------


def test_one_provider_adjustment_segment_with_two_pairs_is_accepted():
    """A single PLB with two pairs round-trips."""
    footer = ["PLB*1234567893*20261231*WO:ABC*25.00*FB*5.00"]
    text = remittance("70.00", [claim("100.00", "100.00")], footer=footer)
    assert "PLB*1234567893*20261231*WO:ABC*25.00*FB*5.00~" in parse(text).x12(
        use_new_lines=False
    )


# --- JSON output -------------------------------------------------------------


def _exact(value) -> Decimal:
    """A JSON number (read as Decimal) or a string, as the Decimal it states."""
    return value if isinstance(value, Decimal) else Decimal(value)


def test_the_json_encoder_keeps_a_decimal_exact():
    """
    The encoder lists Decimal among the types it supports. An amount that
    does not fit a double (18 significant digits here, the X12 maximum) must come back with
    the same value, whether written as a JSON number or as a string.
    """
    amount = Decimal("1234567890123456.78")
    out = json.dumps({"amount": amount}, cls=X12JsonEncoder)
    assert _exact(json.loads(out, parse_float=Decimal)["amount"]) == amount


def test_the_json_encoder_handles_a_representable_decimal_as_a_control():
    amount = Decimal("100.25")
    out = json.dumps({"amount": amount}, cls=X12JsonEncoder)
    assert _exact(json.loads(out, parse_float=Decimal)["amount"]) == amount


# --- malformed amount text, across fields ------------------------------------


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("amount", BAD_FORMS)
def test_malformed_amount_text_is_refused_in_every_amount_field(field, amount):
    """
    Failing-first on main; holds on the current fixer code for BPR02 and is
    expected to for the others. The refusal of digit separators, exponents
    and a plus sign is not specific to BPR02: it covers a claim amount (CLP),
    a service line amount (SVC) and a provider adjustment amount (PLB).
    """
    with pytest.raises(ValidationError):
        parse(_with_amount(field, amount))


@pytest.mark.parametrize("field", FIELDS)
@pytest.mark.parametrize("amount", GOOD_FORMS)
def test_plain_amount_forms_are_still_accepted(field, amount):
    """
    Control (passes on main and on the current fixer code). Leading or
    trailing decimal point, leading zeros, a bare zero and a minus sign are
    plain decimal forms and keep parsing, with the right value.
    """
    model = parse(_with_amount(field, amount))
    assert model is not None
    if field == "bpr":
        got = model.header.bpr_segment.total_actual_provider_payment_amount
        assert got == Decimal(amount)


@pytest.mark.parametrize("amount", ["\u0661\u0662", "\u06f1\u06f2", "\uff11\uff12"])
@pytest.mark.parametrize("field", ["bpr", "clp", "svc", "plb"])
def test_non_ascii_digits_in_an_amount_are_refused(field, amount):
    """
    Failing-first on the current fixer code (its pattern uses a digit class
    that matches Arabic-Indic, extended Arabic-Indic and full-width digits).
    An X12 amount is ASCII digits only. The premise: Decimal reads these
    strings as 12 and the segment would be written back as "12", text the
    file never carried.
    """
    assert Decimal(amount) == 12
    with pytest.raises(ValidationError):
        parse(_with_amount(field, amount))


def test_non_ascii_digits_in_a_claim_level_amt_are_refused():
    """Failing-first on the current fixer code: the same, for AMT02."""
    amt = "AMT*AU*\u0661\u0662"
    with pytest.raises(ValidationError):
        parse(remittance("5", [claim("5", "5") + [amt]]))


@pytest.mark.parametrize("amount", [" 5 ", "5 ", "  .5"])
def test_whitespace_padded_amounts_keep_parsing(amount):
    """
    Control for the decision not to narrow: on main these parsed (to 5 and
    0.5); a fix for malformed amounts must not start refusing them.
    Failing-first on the current fixer code: its pattern is applied to the
    unstripped text and refuses the padding.
    """
    model = parse(remittance(amount, [claim(amount.strip(), amount.strip())]))
    got = model.header.bpr_segment.total_actual_provider_payment_amount
    assert got == Decimal(amount.strip())


# --- CAS pairs: absent versus zero ------------------------------------------


def _cas(*pairs) -> str:
    """CAS*CO then each (reason, amount, quantity) triple, empty strings kept."""
    fields = ["CAS", "CO"]
    for triple in pairs:
        fields.extend(triple)
    return "*".join(fields)


@pytest.mark.parametrize("position", [2, 3, 4, 5, 6])
def test_a_zero_amount_with_no_reason_code_is_refused_in_pairs_2_to_6(position):
    """
    Control on the current fixer code (passes there); on main this was
    accepted, because a zero amount was treated as absent. A pair that has an
    amount (zero is an amount) but no reason code is incomplete.
    """
    pairs = [("45", "10.00", "")] + [("", "", "")] * (position - 2)
    pairs.append(("", "0", ""))
    with pytest.raises(ValidationError):
        parse(remittance("90.00", [claim("100.00", "90.00", cas=[_cas(*pairs)])]))


@pytest.mark.parametrize("position", [1, 2, 3, 4, 5, 6])
def test_a_reason_with_a_zero_amount_is_accepted_in_every_pair(position):
    """
    Failing-first on main; a control on the current fixer code. A reason code
    with an amount of zero is a complete pair in any of the six positions.
    """
    pairs = [("96", "0", "")] * position
    text = remittance("100.00", [claim("100.00", "100.00", cas=[_cas(*pairs)])])
    parse(text)


def test_a_zero_quantity_is_accepted():
    """Failing-first on main only if quantity went through the same truthiness test; a control otherwise."""
    cas = _cas(("45", "10.00", "0"))
    parse(remittance("90.00", [claim("100.00", "90.00", cas=[cas])]))
