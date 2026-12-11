"""
Replays the ClusterFuzzLite seed corpus through the fuzz target without
Atheris, so a change that breaks the target, or a seed that now crashes it,
fails the normal test suite. The target's own checks are in fuzz/fuzz_x12.py.
"""

import importlib.util
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "fuzz" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


TARGET = _load("fuzz_x12")
SEEDS = _load("make_seeds").seeds()


@pytest.mark.parametrize("name", sorted(SEEDS))
def test_seed_passes_the_target(name):
    TARGET.TestOneInput(SEEDS[name].encode())


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"ISA",
        b"ISA*00*" + b"x" * 200,
        SEEDS["835"].replace("~\n", "~\r\n").encode(),
        SEEDS["837p"][:300].encode(),
        SEEDS["837p"].encode("utf-16"),
    ],
)
def test_odd_inputs_pass_the_target(data):
    TARGET.TestOneInput(data)


def test_the_target_catches_lost_segments(monkeypatch):
    """The lost-segment check fires when the models hold fewer segments."""
    monkeypatch.setattr(TARGET, "_segment_count", lambda models: 0)
    with pytest.raises(AssertionError, match="segments but the models hold 0"):
        TARGET.TestOneInput(SEEDS["835"].encode())
