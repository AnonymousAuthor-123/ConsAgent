# ConsAgent

This snapshot contains the Lean 4 formalization and the evaluation dataset manifest.
The verifier implementation and circuit files are not included in this snapshot.

## Formalization

With Lean installed through elan, run the following from the repository root.

```sh
cd lean
lake update
lake exe cache get
lake build
```

The toolchain and mathlib revision are pinned in `lean-toolchain` and
`lakefile.toml`. The first build requires network access.

`ConsAgent.lean` checks the main theorem names, including `consagent_sound`
and `policy_sound`. These results concern the formal calculus under the
assumptions stated in `Soundness.lean`. They do not certify the executable.

## Evaluation manifest

`datasets/manifest.csv` identifies 1,732 circuits by the SHA-256 digest of
each compiled R1CS file. It records the frontend, declared output count and
entry type. The collection includes Circom (1,110), arkworks (19), gnark (85),
jsnark (115), libsnark (13) and ZoKrates (390).
