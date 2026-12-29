# Datasets

## Composition

| Dataset | Count | Notes |
|---|---:|---|
| Circom | 1,110 | Main evaluation frame; 632 native entry points + 478 wrappers from 111 repositories |
| arkworks | 19 | Additional frontend |
| gnark | 85 | Additional frontend |
| jsnark | 115 | Additional frontend |
| libsnark | 13 | Additional frontend |
| ZoKrates | 390 | Additional frontend |
| **Total** | **1,732** | 622 distinct non-Circom R1CS instances |

Row-count distribution (Table 1 of the paper): Circom 363/258/256/87/88/58 (1,110), non-Circom 312/114/79/74/39/4 (622), total 675/372/335/161/127/62 (1,732) over the six ranges `[0,100]`, `(100,1,000]`, `(1,000,10,000]`, `(10,000,100,000]`, `(100,000,1,000,000]`, `>1,000,000`.

## Evaluation samples

- `data/sample-1110.json`: the 1,110-circuit Circom frame (`sample` and `input_sha256`).
- `data/sample-286.json`: the shared 286-circuit subset for RQ2 and the model comparison (`285 + k0012`, 95%/5%, zero-input circuits retained).
- `data/sample-268.json`: an earlier 268-circuit model cohort retained for reference; it overlaps 266 circuits with `sample-286` and differs by 20 circuits (`sample-286` only) and 2 circuits (`sample-268` only: `k0385`, `k0483`).

## Obtaining the raw circuits

Raw third-party circuit binaries are not redistributed. To rebuild or obtain them:

1. Collect sources from the pinned upstream repositories/commits (the paper describes the selection procedure in Section 4.2).
2. Compile native entry points and instantiate wrappers with the official Circom 2.2.3 compiler (`circom --r1cs --sym --O0`) and matching dependency versions.
3. For the five additional frontends, compile R1CS instances with the respective toolchains; wrapper parameters must use concrete arguments from the same source file.
4. Verify each compiled `.r1cs` SHA-256 against the manifests in `data/`.
5. Check each upstream repository license before redistributing any circuit file; otherwise keep only build instructions and hashes.

Symbol maps for curve-extension certificates (`k0003.sym.gz`, `k0197.sym.gz`, `k0211.sym.gz`, `k0556.sym.gz`) are listed in `research/curve_extension/bindings.json` and included in that directory.
