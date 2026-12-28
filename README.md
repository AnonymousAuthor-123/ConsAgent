# ConsAgent

This repository contains the structural proof engine, independent evidence
checkers, Lean formalization and source catalog for the evaluation circuits.
It is a partial research artifact. It does not include the LLM search workers,
model endpoints, baseline runners or compiled third-party benchmark archive.
It cannot reproduce the full experimental tables on its own.

## Quick start

Use Python 3.10 or later with the standard library. Run from the repository
root without Python's optimization flags. The examples are synthetic.

~~~sh
python3 run.py examples/fixed.r1cs
python3 run.py examples/choice.r1cs
python3 run.py examples/choice.r1cs --pair examples/pair.json --out evidence
~~~

The first command returns UNIQUE after replaying the proof. The second returns
OPEN, which means that the enabled rules left an output unresolved. The third
validates a supplied pair of complete assignments and returns NONUNIQUE_VERIFIED.
Use a new output directory on each invocation. Supplying that pair to the fixed
circuit instead returns REJECTED and exit code 1. Evidence directories contain
the original circuit and full assignments. Keep them private.

## Code map

The standalone runner starts from declared inputs and the constant wire.
It accepts version 1 R1CS over the BN254 scalar field.

| Module in src/ | Role |
|---|---|
| algebra.py | Projected row combinations and power chains (IR1, IR4) |
| radix.py | Bounded superincreasing decompositions (IR2) |
| canonical_pack.py, residual.py | Comparator-backed canonical encodings (IR3) and equation views |
| propagate.py, check_steps.py | Propagation and replay of signed-magnitude cases (IR5) |
| replay.py | Independent replay of algebra and bound certificates |
| checker.py | Validation of a supplied pair on the original constraints |
| canonical_r1cs.py, independent_r1cs.py | Separate binary readers |

## Evaluation catalog

The 1,732 distinct SHA-256 digests in [the manifest](datasets/manifest.csv)
identify the exact compiled inputs. [The source catalog](datasets/sources.csv)
adds upstream repository, pinned revision, source path and recorded entry
metadata. Counts are Circom 1,110, arkworks 19, gnark 85, jsnark 115,
libsnark 13 and ZoKrates 390.

For an upstream source, substitute the recorded fields in
https://github.com/OWNER/REPOSITORY/blob/REVISION/SOURCE_PATH.
Repository contains both OWNER and REPOSITORY. Blank targets or parameters
indicate that no corresponding value was recorded. Some instances require
generated wrappers or frontend-specific drivers. Source revisions alone do
not guarantee bit-identical builds. For Circom the evaluation used
`--r1cs --sym --O0`. Use the upstream projects under their respective terms.

To check an existing corpus arranged as FRONTEND/SHA256.r1cs, run
`python3 datasets/check.py /path/to/corpus`. The script checks every file
without uploading anything.

## Lean 4

Install elan, then run the following from the repository root.

~~~sh
cd lean
lake update
lake exe cache get
lake build
~~~

The Lean version and mathlib revision are pinned. The initial build requires
network access. ConsAgent.lean checks the main theorem names, including
consagent_sound and policy_sound. The theorems concern the formal calculus
under the assumptions in Soundness.lean. They do not certify the executable.
