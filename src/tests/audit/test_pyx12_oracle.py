"""
Leg 5: every generator's output passes an independent implementation-guide check.

The other four legs compare the code with itself, so a generator that leaves
out an element the guide requires, or writes a code the guide does not list,
passes them all. pyx12 (BSD, https://github.com/azoner/pyx12) carries its own
maps of the 5010 guides' usage rules, written independently of this project,
so it is used here as an outside check, at test time only; nothing of it is
vendored.

What it found when first run (fixed in the same change):
- the 835 had no BPR16, which the guide requires, and no payer technical
  contact (PER*BL) in loop 1000A;
- the 834 wrote ST03 as 005010X220 instead of 005010X220A1, and set DSB02,
  which the guide marks not used.

pyx12 has no 5010 map for the 270, 271, 276, 277 (as generated) or 837D, so
those sets are not checked here. Its 837 maps are registered under X222A1 and
X223A2; the generated 837P and 837I carry later errata identifiers, so they
are relabelled for the check, which changes nothing else in the file.

Skipped when pyx12 is not installed; CI installs it in its own job.
"""

import io
import logging
from typing import Callable, Dict, List

import pytest

pyx12_params = pytest.importorskip("pyx12.params")
pyx12_document = pytest.importorskip("pyx12.x12n_document")

from x12sdk import generate  # noqa: E402

SEEDS = range(10)

# 837 errata identifiers pyx12 has no map for, and the A1 map that covers them
RELABEL: Dict[str, str] = {
    "005010X222A2": "005010X222A1",
    "005010X223A3": "005010X223A2",
}

GENERATORS: Dict[str, Callable[[int], List[str]]] = {
    "835": lambda seed: [generate.generate_835(seed=seed)],
    "835 with provider adjustments": lambda seed: [
        generate.generate_835(seed=seed, provider_adjustments=2)
    ],
    "834": lambda seed: [generate.generate_834(seed=seed, enrollees=8)],
    "837p": lambda seed: [generate.generate_837p(seed=seed)],
    "837i": lambda seed: [generate.generate_837i(seed=seed)],
    "837p/835 pair": lambda seed: list(
        _pair(generate.generate_claim_pair(seed=seed, claim_type="837p"))
    ),
    "837i/835 pair": lambda seed: list(
        _pair(generate.generate_claim_pair(seed=seed, claim_type="837i"))
    ),
}


def _pair(pair):
    yield pair.claim
    yield pair.remittance


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.ERROR)
        self.messages: List[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


def _pyx12_problems(text: str) -> List[str]:
    """pyx12's errors for one interchange; empty when it accepts it."""
    for old, new in RELABEL.items():
        text = text.replace(old, new)
    handler = _Collect()
    logger = logging.getLogger("pyx12")
    logger.addHandler(handler)
    try:
        # no 999 is requested: pyx12 cannot build one for a set without ST03
        accepted = pyx12_document.x12n_document(
            pyx12_params.params(), io.StringIO(text), None, None
        )
    finally:
        logger.removeHandler(handler)
    if accepted and not handler.messages:
        return []
    return handler.messages or ["rejected, with no message"]


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("name", list(GENERATORS))
def test_generated_files_pass_pyx12(name, seed):
    for text in GENERATORS[name](seed):
        problems = _pyx12_problems(text)
        assert not problems, f"{name}, seed {seed}: " + "; ".join(problems[:5])


def test_the_check_fails_a_file_missing_a_required_element():
    # Without this, a pyx12 that accepted everything would pass every case.
    text = generate.generate_835(seed=1)
    start = text.index("BPR*")
    end = text.index("~", start)
    without_bpr16 = text[:start] + text[start:end].rstrip("0123456789*") + text[end:]
    assert "BPR16" in " ".join(_pyx12_problems(without_bpr16))
