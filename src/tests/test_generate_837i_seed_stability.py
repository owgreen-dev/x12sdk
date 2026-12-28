"""
test_generate_837i_seed_stability.py

A seed is how a caller names a file: the same seed should keep describing the
same submission from one release to the next. Since 3.3.0 the generated 837I
has changed on purpose in three places only, and the remittance that answers it
(generate_claim_pair) in three others:

    837I  the billing provider N403 is nine digits, the old five then 0001
          DTP*434 is a range (RD8) rather than a single date (D8)
          CLM06 is no longer written
    835   BPR16 carries a date, loop 1000A has a PER*BL, and SE01 counts it

Each file is checked for those differences, has them undone, and must then be
what 3.3.0 produced for the same arguments: names, addresses, identifiers,
NPIs, procedures and diagnoses included. The expected values below were
produced by 3.3.0.
"""

import hashlib

import pytest

from x12sdk.generate import (
    ClaimSpec,
    PatientSpec,
    ServiceLineSpec,
    SubmissionSpec,
    generate_837i,
    generate_claim_pair,
)

SEEDS = [0, 1, 7, 42, 1234]

#: "default" leaves dependent_rate unstated; the others put every patient on
#: one branch of the hierarchy.
BRANCHES = {
    "default": {},
    "subscribers": {"dependent_rate": 0.0},
    "dependents": {"dependent_rate": 1.0},
}

#: (seed, branch) -> digests of generate_837i, the pair's claim, its remittance.
DIGESTS = {
    (0, "default"): ("7bb010196aab4103", "9011482d7c784db3", "a40f468ba3a9284a"),
    (0, "subscribers"): ("188e1720b1b70677", "845c99963f3a7faf", "1b58067d3fa6192b"),
    (0, "dependents"): ("c8656aba77a0e8ef", "39d82eafbb5c254f", "79cffee590e9d2f5"),
    (1, "default"): ("8a096a9a68305fdc", "ac109688b7f0e74d", "b08d30525fc6787d"),
    (1, "subscribers"): ("a145867e1770d7b6", "6c20360f8d2e47b8", "00cb14799ca67046"),
    (1, "dependents"): ("8ac895a19697acae", "754006d2311af724", "104d7199875ade56"),
    (7, "default"): ("fd7659c9b90d463d", "9ac7c0c2d7970367", "6d4eba81b1bb9862"),
    (7, "subscribers"): ("665e0f35720023a9", "250df60708d03ad4", "f22e8fee7ca33dff"),
    (7, "dependents"): ("a8d02b844035718e", "c411d73538e5d211", "af9f4f6b9321c32f"),
    (42, "default"): ("ed898138002811d9", "17477cac9d7bf642", "cf243c5d843d6a78"),
    (42, "subscribers"): ("833c2dc7242e29f8", "9f61aa66a36916df", "20322a26adb920cb"),
    (42, "dependents"): ("ed348975f5107b2d", "9bb01462d55d3a07", "0ef8e67acee35716"),
    (1234, "default"): ("c9e431919b7217aa", "febabbd2be087ea5", "abe5f8d2a2fb7df5"),
    (1234, "subscribers"): ("3d2e6223ee3c3d18", "eb2e0079a8976966", "1e4a0f448ec34cef"),
    (1234, "dependents"): ("c9e431919b7217aa", "bec2dd653b524951", "e16e06a9af265d38"),
}

#: seed -> digest of generate_837i for SPEC, which invents no patients.
SPEC_DIGESTS = {
    0: "768bb791b714fc15",
    1: "f5d0b5a610dd3cc7",
    7: "0448277f3e773f8c",
    42: "39fab9e1ff1fc3bb",
    1234: "f073f9aab0556781",
}

#: seed -> BHT, then the billing provider's NM1, N3 and N4 as 3.3.0 wrote them.
BILLING = {
    0: [
        "BHT*0019*00*964406046*20251213*1200*CH",
        "NM1*85*2*DEMO HEALTH CENTER*****XX*2483396943",
        "N3*8072 ELM ST",
        "N4*RIVERSIDE*OH*73759",
    ],
    1: [
        "BHT*0019*00*827342928*20251228*1200*CH",
        "NM1*85*2*SAMPLE CLINIC*****XX*1859574893",
        "N3*6287 FIRST AVE",
        "N4*FRANKLIN*NY*65848",
    ],
    7: [
        "BHT*0019*00*746567716*20251202*1200*CH",
        "NM1*85*2*TEST FAMILY PRACTICE*****XX*2114710496",
        "N3*4663 PARK RD",
        "N4*SPRINGFIELD*MI*56591",
    ],
    42: [
        "BHT*0019*00*949921300*20251218*1200*CH",
        "NM1*85*2*EXAMPLE MEDICAL GROUP*****XX*2388496962",
        "N3*3594 OAK BLVD",
        "N4*SPRINGFIELD*IL*24371",
    ],
    1234: [
        "BHT*0019*00*754474299*20251231*1200*CH",
        "NM1*85*2*DEMO HEALTH CENTER*****XX*2257116303",
        "N3*623 OAK ST",
        "N4*RIVERSIDE*TX*70402",
    ],
}

#: seed -> the remittance's payee, then its first patient.
PAYEE_AND_PATIENT = {
    0: [
        "N1*PE*DEMO HEALTH CENTER*XX*2711220188",
        "NM1*QC*1*ANDERSON*SUSAN****MI*Y250050891",
    ],
    1: [
        "N1*PE*PLACEHOLDER ASSOCIATES*XX*1228303883",
        "NM1*QC*1*MOORE*JANE****MI*Z564680097",
    ],
    7: [
        "N1*PE*SAMPLE CLINIC*XX*2559797115",
        "NM1*QC*1*DOE*JOHN****MI*Z549008934",
    ],
    42: [
        "N1*PE*EXAMPLE MEDICAL GROUP*XX*2242388496",
        "NM1*QC*1*DOE*JOHN****MI*X349817734",
    ],
    1234: [
        "N1*PE*EXAMPLE MEDICAL GROUP*XX*1575977073",
        "NM1*QC*1*ANDERSON*SUSAN****MI*Y796124034",
    ],
}


def _claim(charge: str) -> ClaimSpec:
    return ClaimSpec(charge=charge, lines=[ServiceLineSpec(charge=charge)])


SPEC = SubmissionSpec(
    patients=[
        PatientSpec(claims=[_claim("100.00"), _claim("50.00")]),
        PatientSpec(claims=[_claim("75.00")], dependent=True),
    ]
)


def _split(x12: str):
    return [s.strip() for s in x12.split("~") if s.strip()]


def _digest(segments) -> str:
    return hashlib.sha256("~".join(segments).encode()).hexdigest()[:16]


def _billing_n4(segments) -> int:
    provider = next(i for i, s in enumerate(segments) if s.startswith("NM1*85*"))
    return provider + 2


def _claim_as_in_330(x12: str):
    """The 837I's segments with the three intended changes undone."""
    segments = _split(x12)

    n4 = _billing_n4(segments)
    city = segments[n4].split("*")
    assert city[0] == "N4" and len(city[3]) == 9 and city[3].endswith("0001")
    city[3] = city[3][:5]
    segments[n4] = "*".join(city)

    for i, segment in enumerate(segments):
        elements = segment.split("*")
        if elements[:2] == ["DTP", "434"]:
            first, last = elements[3].split("-")
            assert elements[2] == "RD8" and first == last
            segments[i] = f"DTP*434*D8*{first}"
        elif elements[0] == "CLM":
            assert elements[6] == "", "CLM06 is not written"
            elements[6] = "Y"
            segments[i] = "*".join(elements)
    return segments


def _remittance_as_in_330(x12: str):
    """The 835's segments with the three intended changes undone."""
    segments = _split(x12)

    bpr = next(i for i, s in enumerate(segments) if s.startswith("BPR*"))
    elements = segments[bpr].split("*")
    assert len(elements) == 17 and elements[16] == "20260101"
    assert set(elements[5:16]) == {""}
    segments[bpr] = "*".join(elements[:5])

    segments.remove("PER*BL*SYNTHETIC EDI SUPPORT*TE*8005550100")

    se = next(i for i, s in enumerate(segments) if s.startswith("SE*"))
    _, count, control = segments[se].split("*")
    segments[se] = f"SE*{int(count) - 1}*{control}"
    return segments


@pytest.mark.parametrize("seed", SEEDS)
def test_the_billing_provider_is_the_one_the_seed_named_in_330(seed):
    segments = _claim_as_in_330(generate_837i(seed=seed, claims=3))
    bht = next(s for s in segments if s.startswith("BHT*"))
    n4 = _billing_n4(segments)
    assert [bht, *segments[n4 - 2 : n4 + 1]] == BILLING[seed]


@pytest.mark.parametrize("branch", BRANCHES)
@pytest.mark.parametrize("seed", SEEDS)
def test_a_seeded_837i_is_the_330_file_apart_from_the_intended_changes(seed, branch):
    x12 = generate_837i(seed=seed, claims=3, **BRANCHES[branch])
    assert _digest(_claim_as_in_330(x12)) == DIGESTS[seed, branch][0], x12


@pytest.mark.parametrize("seed", SEEDS)
def test_a_seeded_837i_built_from_a_specification_keeps_its_values(seed):
    x12 = generate_837i(seed=seed, claims=SPEC)
    assert _digest(_claim_as_in_330(x12)) == SPEC_DIGESTS[seed], x12


@pytest.mark.parametrize("seed", SEEDS)
def test_a_seeded_pair_keeps_its_payee_and_patient(seed):
    pair = generate_claim_pair(seed=seed, claims=3, claim_type="837i")
    segments = _split(pair.remittance)
    assert [
        next(s for s in segments if s.startswith("N1*PE*")),
        next(s for s in segments if s.startswith("NM1*QC*")),
    ] == PAYEE_AND_PATIENT[seed]


@pytest.mark.parametrize("branch", BRANCHES)
@pytest.mark.parametrize("seed", SEEDS)
def test_a_seeded_837i_pair_is_the_330_pair_apart_from_the_intended_changes(
    seed, branch
):
    pair = generate_claim_pair(
        seed=seed, claims=3, claim_type="837i", **BRANCHES[branch]
    )
    _, claim_digest, remittance_digest = DIGESTS[seed, branch]
    assert _digest(_claim_as_in_330(pair.claim)) == claim_digest, pair.claim
    assert _digest(_remittance_as_in_330(pair.remittance)) == remittance_digest, (
        pair.remittance
    )
