#!/bin/bash -eu
# Builds the fuzz targets in fuzz/ with their seed corpus (ClusterFuzzLite).
pip3 install .
for fuzzer in fuzz/fuzz_*.py; do
  # x12sdk imports each transaction set's modules by name, which PyInstaller
  # cannot see, so every submodule is collected explicitly.
  compile_python_fuzzer "$fuzzer" --collect-submodules=x12sdk
done
python3 fuzz/make_seeds.py "$WORK/seeds"
(cd "$WORK/seeds" && zip -q "$OUT/fuzz_x12_seed_corpus.zip" ./*)
