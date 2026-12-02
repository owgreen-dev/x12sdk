"""
test_bpr_wire_transfer_fields.py

BPR04 = FWT (wire transfer) must require the same nine DFI and account fields
as ACH and BOP. The validator tested for the code "FTW", which is not a value
of the payment-method enum, so a wire-transfer BPR with those fields missing
was accepted. Inputs are built inline.
"""

import pytest
from pydantic import ValidationError

import x12sdk.v4010.segments as v4010
import x12sdk.v5010.segments as v5010

DFI_FIELDS = {
    "sender_dfi_qualifier": "01",
    "sender_dfi_id": "123456789",
    "sender_account_qualifier": "DA",
    "sender_account_number": "1111222233",
    "payer_identifier": "1999999999",
    "receiver_dfi_qualifier": "01",
    "receiver_bank_id_number": "987654321",
    "receiver_account_qualifier": "DA",
    "receiver_account_number": "4444555566",
}

VERSIONS = pytest.mark.parametrize("segments", [v5010, v4010], ids=["v5010", "v4010"])


def build(segments, method, drop=(), **extra):
    data = {
        "transaction_handling_code": "I",
        "total_actual_provider_payment_amount": "150.00",
        "credit_debit_flag_code": "C",
        "payment_method_code": method,
    }
    if method == "ACH":
        data["payment_format_code"] = "CCP"
    data.update({k: v for k, v in DFI_FIELDS.items() if k not in drop})
    data.update(extra)
    return segments.BprSegment(**data)


def build_bare(segments, method, **extra):
    data = {
        "transaction_handling_code": "I",
        "total_actual_provider_payment_amount": "150.00",
        "credit_debit_flag_code": "C",
        "payment_method_code": method,
    }
    if method == "ACH":
        data["payment_format_code"] = "CCP"
    data.update(extra)
    return segments.BprSegment(**data)


@VERSIONS
def test_fwt_with_all_dfi_fields_missing_is_rejected(segments):
    with pytest.raises(ValidationError, match="required for electronic transactions"):
        build_bare(segments, "FWT")


@VERSIONS
def test_fwt_with_one_dfi_field_missing_is_rejected(segments):
    with pytest.raises(ValidationError, match="receiver_account_number is required"):
        build(segments, "FWT", drop=("receiver_account_number",))


@VERSIONS
def test_fwt_with_all_dfi_fields_is_accepted(segments):
    bpr = build(segments, "FWT")
    assert bpr.payment_method_code == "FWT"


@VERSIONS
@pytest.mark.parametrize("method", ["ACH", "BOP"])
def test_ach_and_bop_missing_fields_still_rejected(segments, method):
    with pytest.raises(ValidationError, match="required for electronic transactions"):
        build_bare(segments, method)
    with pytest.raises(ValidationError, match="sender_dfi_id is required"):
        build(segments, method, drop=("sender_dfi_id",))


@VERSIONS
@pytest.mark.parametrize("method", ["ACH", "BOP"])
def test_ach_and_bop_complete_still_accepted(segments, method):
    assert build(segments, method).payment_method_code == method


@VERSIONS
@pytest.mark.parametrize("method", ["CHK", "NON"])
def test_check_and_non_need_no_dfi_fields(segments, method):
    assert build_bare(segments, method).payment_method_code == method


@VERSIONS
def test_ftw_is_not_a_payment_method(segments):
    # "FTW" is not a member of PaymentMethodCode, so it is rejected as an enum value.
    with pytest.raises(ValidationError, match="payment_method_code"):
        build(segments, "FTW")
