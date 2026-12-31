"""
The "One row per claim" example in docs/guide/835-to-dataframe.md gives one row
for each claim payment (CLP) in the file, so the claim amounts add up to the
file's total: also when a claim is reversed and paid again under the same claim
number, and when a claim is paid without service lines.

The "Amounts are exact" example adds up the lines of a file that has a claim
without any.

The examples are taken from the page itself. Every file is generated.
"""

import pathlib
import re
from decimal import Decimal

import pytest

from x12sdk.generate import generate_835
from x12sdk.validation import check

PAGE = pathlib.Path(__file__).parents[2] / "docs" / "guide" / "835-to-dataframe.md"


def example(heading: str) -> str:
    """The first Python block under the heading."""
    text = PAGE.read_text(encoding="utf-8")
    _, found, section = text.partition(f"\n## {heading}\n")
    assert found, "the page has no such heading"
    block = re.search(r"```python\n(.*?)```", section.split("\n## ")[0], re.S)
    assert block, "the section has no Python example"
    return block.group(1)


def parts():
    """A generated 835 as elements: (before the claims, the claims, after them)."""
    text = generate_835(seed=5, claims=3)
    segments = [line.strip().split("*") for line in text.split("~") if line.strip()]
    starts = [i for i, segment in enumerate(segments) if segment[0] == "CLP"]
    end = next(i for i, s in enumerate(segments) if s[0] in ("PLB", "SE"))
    bounds = [*starts, end]
    claims = [segments[a:b] for a, b in zip(bounds, bounds[1:])]
    assert len(claims) == 3
    return segments[: starts[0]], claims, segments[end:]


def join(before, claims, after, paid_change=Decimal(0)) -> str:
    """The file again, with BPR02 and SE01 made to agree with its claims."""
    segments = [list(s) for s in [*before, *sum(claims, []), *after]]
    names = [segment[0] for segment in segments]
    payment = segments[names.index("BPR")]
    payment[2] = str(Decimal(payment[2]) + paid_change)
    first, last = names.index("ST"), names.index("SE")
    segments[last][1] = str(last - first + 1)
    return "".join("*".join(segment) + "~\n" for segment in segments)


def as_generated() -> str:
    return join(*parts())


def reversed_and_paid_again() -> str:
    before, claims, after = parts()
    original = claims[0]
    assert {segment[0] for segment in original} == {"CLP", "NM1", "SVC"}

    reversal = [list(segment) for segment in original]
    reversal[0][2] = "22"
    for segment in reversal:
        amounts = {"CLP": (3, 4), "SVC": (2, 3)}.get(segment[0], ())
        for position in amounts:
            segment[position] = str(-Decimal(segment[position]))

    # paid again, with 10.00 of the first line left to the patient
    less = Decimal("10.00")
    again = [list(segment) for segment in original]
    again[0][4] = str(Decimal(again[0][4]) - less)
    again[0][5] = str(less)
    line = next(i for i, segment in enumerate(again) if segment[0] == "SVC")
    again[line][3] = str(Decimal(again[line][3]) - less)
    again.insert(line + 1, ["CAS", "PR", "3", str(less)])

    return join(before, [original, reversal, again, *claims[1:]], after, -less)


def without_service_lines() -> str:
    before, claims, after = parts()
    # any adjustment moves from the lines to the claim, so it still balances
    claim = claims[1]
    header, *rest = [segment for segment in claim if segment[0] != "SVC"]
    adjustments = [segment for segment in rest if segment[0] == "CAS"]
    others = [segment for segment in rest if segment[0] != "CAS"]
    claims[1] = [header, *adjustments, *others]
    return join(before, claims, after)


@pytest.mark.parametrize(
    "build", [as_generated, reversed_and_paid_again, without_service_lines]
)
def test_the_example_has_one_row_per_claim_payment(build):
    pandas = pytest.importorskip("pandas")
    from x12sdk.tables import to_dataframe

    text = build()
    result = check(text)
    assert result.valid, result.problems
    payments = [
        (clp[1], clp[2], *(Decimal(amount) if amount else None for amount in clp[3:6]))
        for clp in (line.split("*") for line in re.split(r"~\s*", text))
        if clp[0] == "CLP"
    ]

    frame = to_dataframe(text)
    assert len(frame) > len(payments)  # some claim has several lines
    namespace = {"frame": frame}
    exec(compile(example("One row per claim"), PAGE.name, "exec"), namespace)
    claims = namespace["claims"]

    columns = ["patient_control_number", "claim_status_code"]
    columns += ["claim_charge", "claim_paid", "claim_patient_responsibility"]
    rows = [
        tuple(None if pandas.isna(value) else value for value in row)
        for row in claims[columns].itertuples(index=False, name=None)
    ]
    assert rows == payments
    if build is reversed_and_paid_again:
        assert any(row[4] for row in rows)
    assert sum(claims["claim_paid"], Decimal(0)) == sum(p[3] for p in payments)


def test_the_exact_total_with_a_claim_without_service_lines(capsys):
    pytest.importorskip("pandas")
    from x12sdk.tables import to_dataframe

    text = without_service_lines()
    segments = [line.split("*") for line in re.split(r"~\s*", text)]
    paid = [Decimal(segment[3]) for segment in segments if segment[0] == "SVC"]

    namespace = {"frame": to_dataframe(text)}
    exec(compile(example("Amounts are exact"), PAGE.name, "exec"), namespace)
    assert Decimal(capsys.readouterr().out.split()[0]) == sum(paid)
