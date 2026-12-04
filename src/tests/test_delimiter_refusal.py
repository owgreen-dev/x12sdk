import pytest

from x12sdk.models import X12Delimiters
from x12sdk.v5010.segments import EqSegment, HiSegment, IsaSegment, Nm1Segment


def test_refuse_segment_terminator_in_scalar_string():
    segment = Nm1Segment(
        segment_name="NM1",
        entity_identifier_code="IL",
        entity_type_qualifier="1",
        name_last_or_organization_name="DOE~INJECTION",
    )
    with pytest.raises(
        ValueError, match="contains an X12 delimiter character"
    ) as exc_info:
        segment.x12()
    assert "Nm1Segment.name_last_or_organization_name" in str(exc_info.value)
    assert "DOE~INJECTION" not in str(exc_info.value)


def test_refuse_element_separator_in_scalar_string():
    segment = Nm1Segment(
        segment_name="NM1",
        entity_identifier_code="IL",
        entity_type_qualifier="1",
        name_last_or_organization_name="DOE*EXTRA",
    )
    with pytest.raises(
        ValueError, match="contains an X12 delimiter character"
    ) as exc_info:
        segment.x12()
    assert "Nm1Segment.name_last_or_organization_name" in str(exc_info.value)
    assert "DOE*EXTRA" not in str(exc_info.value)


def test_allow_component_and_repetition_separators_in_scalar_string():
    # In scalar fields (every=False), component (:) and repetition (^) separators are permitted
    segment = Nm1Segment(
        segment_name="NM1",
        entity_identifier_code="IL",
        entity_type_qualifier="1",
        name_last_or_organization_name="DOE:JR^III",
    )
    raw = segment.x12()
    assert "DOE:JR^III" in raw


@pytest.mark.parametrize("delimiter", ["~", "*", ":", "^"])
def test_refuse_all_delimiters_in_composite_elements(delimiter):
    # In composite/multi-value fields (every=True), all four delimiters must be refused
    segment = HiSegment(
        health_care_code_1=["BK", f"8901{delimiter}BAD"],
    )
    with pytest.raises(
        ValueError, match="contains an X12 delimiter character"
    ) as exc_info:
        segment.x12()
    assert "HiSegment.health_care_code_1" in str(exc_info.value)
    assert f"8901{delimiter}BAD" not in str(exc_info.value)


def test_isa_delimiter_fields_are_exempt():
    # ISA11 and ISA16 carry delimiters and must be allowed through serialization
    isa = IsaSegment(
        segment_name="ISA",
        authorization_information_qualifier="00",
        authorization_information="          ",
        security_information_qualifier="00",
        security_information="          ",
        interchange_sender_qualifier="ZZ",
        interchange_sender_id="SENDER         ",
        interchange_receiver_qualifier="ZZ",
        interchange_receiver_id="RECEIVER       ",
        interchange_date="260101",
        interchange_time="1200",
        repetition_separator="^",
        interchange_control_version_number="00501",
        interchange_control_number="000000001",
        acknowledgment_requested="0",
        interchange_usage_indicator="T",
        component_element_separator=":",
    )
    raw = isa.x12()
    assert "^" in raw
    assert ":" in raw


def test_isa_non_delimiter_fields_still_refuse_delimiters():
    isa = IsaSegment(
        segment_name="ISA",
        authorization_information_qualifier="00",
        authorization_information="INJECT*DEL",
        security_information_qualifier="00",
        security_information="          ",
        interchange_sender_qualifier="ZZ",
        interchange_sender_id="SENDER         ",
        interchange_receiver_qualifier="ZZ",
        interchange_receiver_id="RECEIVER       ",
        interchange_date="260101",
        interchange_time="1200",
        repetition_separator="^",
        interchange_control_version_number="00501",
        interchange_control_number="000000001",
        acknowledgment_requested="0",
        interchange_usage_indicator="T",
        component_element_separator=":",
    )
    with pytest.raises(ValueError, match="contains an X12 delimiter character"):
        isa.x12()


def test_custom_delimiters_enforced():
    custom = X12Delimiters(
        element_separator="|",
        segment_terminator="!",
        component_separator="%",
        repetition_separator="@",
    )
    # Default delimiters are now ordinary data characters under custom delimiters
    segment = Nm1Segment(
        segment_name="NM1",
        entity_identifier_code="IL",
        entity_type_qualifier="1",
        name_last_or_organization_name="DOE*~DATA",
    )
    raw = segment.x12(custom_delimiters=custom)
    assert "DOE*~DATA" in raw

    # Custom delimiters must be refused
    bad_segment = Nm1Segment(
        segment_name="NM1",
        entity_identifier_code="IL",
        entity_type_qualifier="1",
        name_last_or_organization_name="DOE|INJECTION",
    )
    with pytest.raises(ValueError, match="contains an X12 delimiter character"):
        bad_segment.x12(custom_delimiters=custom)


@pytest.mark.parametrize("delimiter", ["~", "*", ":", "^"])
def test_refuse_all_delimiters_in_repeating_elements(delimiter):
    # In repeating fields (every=True, is_component=False), all four delimiters must be refused
    segment = EqSegment(
        service_type_code=["30", f"1{delimiter}BAD"],
    )
    with pytest.raises(
        ValueError, match="contains an X12 delimiter character"
    ) as exc_info:
        segment.x12()
    assert "EqSegment.service_type_code" in str(exc_info.value)
    assert f"1{delimiter}BAD" not in str(exc_info.value)


def test_custom_delimiters_enforced_in_multivalue_elements():
    custom = X12Delimiters(
        element_separator="|",
        segment_terminator="!",
        component_separator="%",
        repetition_separator="@",
    )
    # Default delimiters are allowed in composite elements under custom delimiters
    segment = HiSegment(
        health_care_code_1=["BK", "8901:^~*"],
    )
    raw = segment.x12(custom_delimiters=custom)
    assert "8901:^~*" in raw

    # Custom component and repetition separators must be refused in composite/repeating elements
    for bad_char in ("!", "|", "%", "@"):
        bad = HiSegment(health_care_code_1=["BK", f"8901{bad_char}BAD"])
        with pytest.raises(ValueError, match="contains an X12 delimiter character"):
            bad.x12(custom_delimiters=custom)
