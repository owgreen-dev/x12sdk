"""
The 277CA health care claim acknowledgment (005010X214).

Pinned here:
- the samples read into HealthCareClaimAcknowledgment with the hierarchy
  intact: source, receiver, billing provider, patient, one 2200D per claim and
  a 2220D per rejected service line;
- a second claim for the same patient opens a new 2200D, also after a service
  line loop;
- a rejected unit of work stops at the receiver level, and may not carry
  billing provider levels;
- HL04 must say whether a child level follows;
- STC03 accepts WQ and U only; STC01 keeps the status triple as written;
- the receipt and process dates appear once each; a count or amount qualifier
  appears at most once per loop, and the receiver and provider levels accept
  only their own count qualifiers (90/AA and QA/QC);
- a service line needs its line item control number (REF FJ);
- BHT01, BHT02 and BHT06 accept only 0085, 08 and TH;
- a 277CA written with write_transactions gets GS01 HN.

Every input is built from invented values: a sample under
resources/277_005010X214, or one changed inline.
"""

import os

import pytest
from pydantic import ValidationError

from x12sdk.io import X12ModelReader, write_transactions
from x12sdk.v5010.x12_277_005010X214.transaction_set import (
    HealthCareClaimAcknowledgment,
)

from .support import resources_directory

SAMPLES = os.path.join(resources_directory, "277_005010X214")


def sample_text(name: str) -> str:
    with open(os.path.join(SAMPLES, name)) as f:
        return f.read()


def read_one(x12: str) -> HealthCareClaimAcknowledgment:
    with X12ModelReader(x12) as reader:
        models = list(reader.models())
    assert len(models) == 1
    return models[0]


def changed(name: str, *replacements, se_delta: int = 0) -> str:
    """A sample with each (old, new) replacement applied once, and SE01 moved by se_delta."""
    text = sample_text(name)
    for old, new in replacements:
        assert old in text, old
        text = text.replace(old, new, 1)
    if se_delta:
        start = text.index("SE*") + 3
        end = text.index("*", start)
        text = text[:start] + str(int(text[start:end]) + se_delta) + text[end:]
    return text


def test_one_accepted_one_rejected():
    ack = read_one(sample_text("one-accepted-one-rejected.277"))
    assert isinstance(ack, HealthCareClaimAcknowledgment)
    (source,) = ack.loop_2000a
    assert source.loop_2100a.nm1_segment.entity_identifier_code == "PR"
    dates = [dtp.date_time_qualifier for dtp in source.loop_2200a.dtp_segment]
    assert dates == ["050", "009"]

    (receiver,) = source.loop_2000b
    assert receiver.loop_2200b.trn_segment.reference_identification_1 == "BATCH0042"
    assert receiver.loop_2200b.stc_segment[0].health_care_claim_status_1 == "A1:19:PR"
    totals = {
        qty.quantity_qualifier: str(qty.quantity)
        for qty in receiver.loop_2200b.qty_segment
    }
    assert totals == {"90": "1", "AA": "1"}

    (provider,) = receiver.loop_2000c
    assert provider.loop_2100c.nm1_segment.identification_code_qualifier == "XX"
    assert provider.loop_2200c.stc_segment[0].status_effective_date is None

    claims = [
        (claim.trn_segment.reference_identification_1, claim.stc_segment[0].action_code)
        for patient in provider.loop_2000d
        for claim in patient.loop_2200d
    ]
    assert claims == [("PCN-DEMO-0001", "WQ"), ("PCN-DEMO-0002", "U")]
    accepted = provider.loop_2000d[0].loop_2200d[0]
    assert accepted.ref_segment[0].reference_identification == "26339000000101"
    assert str(accepted.stc_segment[0].total_claim_charge_amount) == "150.00"


def test_rejected_unit_of_work_stops_at_the_receiver():
    ack = read_one(sample_text("rejected-unit-of-work.277"))
    source = ack.loop_2000a[0]
    assert source.loop_2100a.nm1_segment.entity_identifier_code == "AY"
    (receiver,) = source.loop_2000b
    assert receiver.hl_segment.hierarchical_child_code == "0"
    assert receiver.loop_2000c is None
    assert receiver.loop_2200b.stc_segment[0].action_code == "U"


def test_rejected_service_lines():
    ack = read_one(sample_text("rejected-service-line.277"))
    provider = ack.loop_2000a[0].loop_2000b[0].loop_2000c[0]
    assert provider.loop_2200c.ref_segment[0].reference_identification_qualifier == (
        "TJ"
    )
    (claim,) = provider.loop_2000d[0].loop_2200d
    assert [ref.reference_identification_qualifier for ref in claim.ref_segment] == [
        "D9",
        "BLT",
    ]
    assert claim.dtp_segment.date_time_period_format_qualifier == "RD8"
    first, second = claim.loop_2220d
    assert first.svc_segment.composite_medical_procedure_identifier_1 == "NU:0450"
    assert first.svc_segment.line_item_provider_payment_amount is None
    assert first.stc_segment[0].total_claim_charge_amount is None
    assert first.ref_segment[0].reference_identification == "LINE-DEMO-1"
    assert second.dtp_segment is None
    assert second.ref_segment[0].reference_identification == "2"


def test_second_claim_after_a_service_line_opens_a_new_claim_loop():
    x12 = changed(
        "rejected-service-line.277",
        (
            "REF*FJ*2~\n",
            "REF*FJ*2~\nTRN*2*PCN-DEMO-0004~\nSTC*A2:20:PR*20261205*WQ*0~\n"
            "DTP*472*D8*20261112~\n",
        ),
        se_delta=3,
    )
    claims = read_one(x12).loop_2000a[0].loop_2000b[0].loop_2000c[0]
    claims = claims.loop_2000d[0].loop_2200d
    assert [c.trn_segment.reference_identification_1 for c in claims] == [
        "PCN-DEMO-0003",
        "PCN-DEMO-0004",
    ]
    assert len(claims[0].loop_2220d) == 2
    assert claims[1].loop_2220d is None


def test_second_and_third_status_are_kept():
    x12 = changed(
        "one-accepted-one-rejected.277",
        (
            "STC*A7:562:85*20261205*U*125.00~",
            "STC*A7:562:85*20261205*U*125.00******A7:128:85*A8:254~",
        ),
    )
    claim = read_one(x12).loop_2000a[0].loop_2000b[0].loop_2000c[0].loop_2000d[1]
    stc = claim.loop_2200d[0].stc_segment[0]
    assert (stc.health_care_claim_status_2, stc.health_care_claim_status_3) == (
        "A7:128:85",
        "A8:254",
    )


@pytest.mark.parametrize(
    "old, new",
    [
        ("HL*2*1*21*1~", "HL*2*1*21*0~"),  # providers follow but HL04 is 0
        ("HL*3*2*19*1~", "HL*3*2*19*0~"),  # patients follow but HL04 is 0
    ],
)
def test_hl04_must_match_what_follows(old, new):
    with pytest.raises(ValidationError, match="HL04"):
        read_one(changed("one-accepted-one-rejected.277", (old, new)))


def test_hl04_of_one_with_nothing_following_is_rejected():
    x12 = changed("rejected-unit-of-work.277", ("HL*2*1*21*0~", "HL*2*1*21*1~"))
    with pytest.raises(ValidationError, match="HL04"):
        read_one(x12)


def test_rejected_unit_of_work_with_providers_is_rejected():
    x12 = changed(
        "one-accepted-one-rejected.277",
        ("STC*A1:19:PR*20261205*WQ*275.00~", "STC*A3:496:41*20261205*U*275.00~"),
    )
    with pytest.raises(ValidationError, match="rejected unit of work"):
        read_one(x12)


@pytest.mark.parametrize("action", ["", "WP", "A", "u"])
def test_stc03_accepts_wq_and_u_only(action):
    x12 = changed(
        "one-accepted-one-rejected.277",
        (
            "STC*A7:562:85*20261205*U*125.00~",
            f"STC*A7:562:85*20261205*{action}*125.00~",
        ),
    )
    with pytest.raises(ValidationError):
        read_one(x12)


def test_claim_status_needs_its_charge_amount():
    x12 = changed(
        "one-accepted-one-rejected.277",
        ("STC*A7:562:85*20261205*U*125.00~", "STC*A7:562:85*20261205*U~"),
    )
    with pytest.raises(ValidationError):
        read_one(x12)


@pytest.mark.parametrize(
    "replacement, se_delta",
    [
        (("DTP*009*D8*20261205~\n", "DTP*050*D8*20261205~\n"), 0),  # receipt date twice
        (("DTP*009*D8*20261205~\n", ""), -1),  # no process date
        (("QTY*AA*1~\nAMT*YU", "QTY*90*1~\nAMT*YU"), 0),  # accepted count twice
        (
            ("QTY*AA*1~\nAMT*YU", "QTY*QC*1~\nAMT*YU"),
            0,
        ),  # provider qualifier at receiver
        (("QTY*QC*1~", "QTY*AA*1~"), 0),  # receiver qualifier at provider
        (("AMT*YY*125.00~\nHL*3", "AMT*YU*125.00~\nHL*3"), 0),  # accepted amount twice
    ],
)
def test_dates_and_totals(replacement, se_delta):
    x12 = changed("one-accepted-one-rejected.277", replacement, se_delta=se_delta)
    with pytest.raises(ValidationError):
        read_one(x12)


def test_service_line_needs_its_line_item_control_number():
    x12 = changed("rejected-service-line.277", ("REF*FJ*2~", "REF*XZ*RX0001~"))
    with pytest.raises(ValidationError, match="REF FJ"):
        read_one(x12)


@pytest.mark.parametrize(
    "bht",
    [
        "BHT*0010*08*ACK20261205A*20261205*0930*TH~",
        "BHT*0085*06*ACK20261205A*20261205*0930*TH~",
        "BHT*0085*08*ACK20261205A*20261205*0930*DG~",
    ],
)
def test_bht_values(bht):
    x12 = changed(
        "one-accepted-one-rejected.277",
        ("BHT*0085*08*ACK20261205A*20261205*0930*TH~", bht),
    )
    with pytest.raises(ValidationError):
        read_one(x12)


def test_written_277ca_gets_functional_identifier_hn():
    ack = read_one(sample_text("one-accepted-one-rejected.277"))
    written = write_transactions([ack], sender_id="PAYERSIM01", receiver_id="SUBMTR01")
    flat = written.replace("\n", "")
    assert "~GS*HN*PAYERSIM01*SUBMTR01*" in flat
    assert "*X*005010X214~ST*277*" in flat
    again = read_one(written)
    assert again.x12() == ack.x12()
