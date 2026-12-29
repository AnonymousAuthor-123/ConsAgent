# Third-Party Components

ConsAgent itself is released under the Apache License, Version 2.0 (`LICENSE`). The repository does not bundle third-party binaries or benchmark circuits; the following external components are required to reproduce the experiments and retain their own licenses and terms of use:

| Component | Use | Upstream / license |
|---|---|---|
| cvc5 | Finite-field SMT queries (`gb` and `split` configurations) | https://github.com/cvc5/cvc5 (see upstream license) |
| Picus / Racket | Native uniqueness propagation (used through a Picus/Racket toolchain) | https://github.com/Veridise/Picus; https://racket-lang.org (see upstream licenses) |
| ConsCS | Baseline verifier | https://github.com/jinan789/ConsCS (see upstream license) |
| CIVER (flat configuration) | Baseline verifier | see the CIVER publication and artifact terms |
| ScaleCirc | Baseline reuse framework paired with Picus and ConsCS | see the ScaleCirc publication and artifact terms |
| Lean 4 / mathlib | Formalization in `lean/` | https://lean-lang.org; https://github.com/leanprover-community/mathlib4 (Apache-2.0) |
| Circom compiler | Circuit compilation (`--r1cs --sym --O0`) | https://github.com/iden3/circom (see upstream license) |
| Evaluation circuits | 1,732 R1CS instances from upstream repositories | each upstream repository retains its own license; only hashes and source catalog entries are redistributed here |

Users are responsible for obtaining these components under their respective licenses and for complying with the terms of the circuit repositories they download or rebuild.
