"""Complete original-R1CS counterexample checking; model explanations are not input."""
import hashlib,json,uuid
from pathlib import Path
from canonical_r1cs import check_pair,read,P
from independent_r1cs import read_r1cs

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def verify(raw,pair,expected_hash,out):
    raw=Path(raw);out=Path(out);out.mkdir(parents=True,exist_ok=False)
    (out/'circuit.r1cs').write_bytes(raw.read_bytes())
    (out/'witnesses.json').write_text(json.dumps(pair),encoding='utf-8')
    raw=out/'circuit.r1cs'
    try:
        if sha(raw)!=expected_hash:raise ValueError('raw binding mismatch')
        if not isinstance(pair,list) or len(pair)!=2:raise ValueError('exactly two complete assignments required')
        primary,ws=check_pair(raw,*pair)
        boundary,rows=read_r1cs(raw);nw,no,npub,npriv=boundary
        # Independent parser and arithmetic traversal; no reuse of canonical rows.
        for w in ws:
            if len(w)!=nw or w[0]!=1:raise ValueError('independent witness boundary mismatch')
            for index,row in enumerate(rows):
                values=[sum(int(coef)*w[wire] for wire,coef in lc.items())%P for lc in row]
                if (values[0]*values[1]-values[2])%P:raise ValueError('independent row violation '+str(index))
        ins=list(range(1+no,1+no+npub+npriv));outs=list(range(1,1+no))
        if any(ws[0][i]!=ws[1][i] for i in ins):raise ValueError('independent input mismatch')
        changed=[i for i in outs if ws[0][i]!=ws[1][i]]
        if not changed:raise ValueError('independent outputs identical')
        result=dict(status='NONUNIQUE_VERIFIED',raw_sha256=expected_hash,primary=primary,independent=dict(rows_per_assignment=len(rows),same_inputs=ins,different_outputs=changed),trust_boundary='Python runtime, two non-formalized binary parsers and exact modular arithmetic checkers; no Lean claim')
    except (ValueError,TypeError,IndexError) as e:
        result=dict(status='REJECTED',reason=str(e),raw_sha256=sha(raw))
    result['checker_hashes']={n:sha(Path(__file__).parent/n) for n in ['checker.py','canonical_r1cs.py','independent_r1cs.py']}
    (out/'result.json').write_text(json.dumps(result,indent=2))
    files={p.name:sha(p) for p in out.iterdir() if p.is_file()}
    (out/'bundle.json').write_text(json.dumps(files,indent=2))
    return dict(**result,evidence=dict(bundle=str(out/'bundle.json'),sha256=sha(out/'bundle.json')))

def replay(bundle):
    p=Path(bundle);files=json.loads(p.read_text())
    if any(Path(n).name!=n or sha(p.parent/n)!=h for n,h in files.items()):raise ValueError('evidence integrity failure')
    old=json.loads((p.parent/'result.json').read_text())
    return verify(p.parent/'circuit.r1cs',json.loads((p.parent/'witnesses.json').read_text()),old['raw_sha256'],p.parent.parent/('replay-'+uuid.uuid4().hex))
