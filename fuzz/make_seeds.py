"""Writes the seed corpus for fuzz_x12.py: one generated file per set, plus the samples."""

import pathlib
import sys

from x12sdk import generate

ROOT = pathlib.Path(__file__).resolve().parent.parent
SAMPLES = ROOT / "src" / "tests" / "resources"


def seeds() -> dict:
    found = {
        "837p": generate.generate_837p(seed=1, claims=2),
        "837i": generate.generate_837i(seed=1, claims=2),
        "837d": generate.generate_837d(seed=1, claims=2),
        "835": generate.generate_835(seed=1, claims=2),
        "834": generate.generate_834(seed=1, enrollees=2),
        "270": generate.generate_270(seed=1, members=2),
        "271": generate.generate_271(seed=1, members=2),
        "276": generate.generate_276(seed=1, patients=2),
        "277": generate.generate_277(seed=1, patients=2),
    }
    for folder in ("999_005010X231A1", "277_005010X214"):
        for path in sorted((SAMPLES / folder).iterdir()):
            found[path.name] = path.read_text()
    return found


def main(out: str) -> None:
    target = pathlib.Path(out)
    target.mkdir(parents=True, exist_ok=True)
    for name, text in seeds().items():
        (target / f"{name}.x12").write_text(text)


if __name__ == "__main__":
    main(sys.argv[1])
