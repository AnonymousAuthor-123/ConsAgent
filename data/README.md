# Dataset manifests

This directory contains frozen sample manifests with only circuit IDs and SHA-256 hashes of the original `.r1cs` files:

- `sample-1110.json`: the 1,110-circuit Circom evaluation frame (`sample` list and `input_sha256` map).
- `sample-286.json`: the fixed 286-circuit subset used for RQ2 ablation and RQ3 model comparison (`285 + k0012`, 95%/5% frame, zero-input circuits retained).
- `sample-268.json`: the earlier 268-circuit model cohort (seed 20261202). It overlaps 266 circuits with `sample-286`; `sample-286` additionally contains 20 circuits not in `sample-268`, and `sample-268` contains `k0385` and `k0483`.

## Dataset composition (paper)

| Dataset | Count | Notes |
|---|---:|---|
| Circom | 1,110 | 632 native entry points + 478 wrappers, from 111 repositories |
| arkworks | 19 | additional frontends |
| gnark | 85 | additional frontends |
| jsnark | 115 | additional frontends |
| libsnark | 13 | additional frontends |
| ZoKrates | 390 | additional frontends |
| **Total** | **1,732** | |

Non-Circom frontends jointly contribute 622 distinct R1CS instances (one matrix is shared by arkworks and libsnark).

## Obtaining the raw circuits

Raw circuits are not redistributed in this repository. To rebuild or obtain them:

1. Collect Circom sources from the pinned upstream repositories/commits (the search frame is the GitHub top-200 starred repositories; the paper lists the selection procedure in Section 4).
2. Compile native entry points and instantiate wrappers with the official Circom 2.2.3 compiler (`circom --r1cs --sym --O0`) and the corresponding dependency versions.
3. For the five additional frontends, build/compile the R1CS instances with the respective toolchains; wrapper parameters must be concrete arguments from the same source file.
4. Verify each compiled `.r1cs` SHA-256 against the manifests in this directory.
5. Check each upstream repository's license before redistributing any circuit file; if redistribution is not permitted, keep the build script and hashes only.

## Symbol files for curve-extension certificates

`research/curve_extension/bindings.json` lists four symbol maps (`k0003.sym.gz`, `k0197.sym.gz`, `k0211.sym.gz`, `k0556.sym.gz`) required only when replaying curve-extension row certificates. They are included under `research/curve_extension/`.
