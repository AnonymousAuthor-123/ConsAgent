"""Positive curve and encoding checks, enabled when a raw-bound symbol map is available."""
import hashlib
import json
from pathlib import Path
from bound_rows import Bound
from branches import (coordinate_bounds, doubles_ed, infinity_branch, signature_gate,
                      strict_bits, tangent_identity, variable_doubles)
from fixed_base import fixed_base

HERE=Path(__file__).resolve().parent


def available(digest):
    return json.loads((HERE/"bindings.json").read_bytes()).get(digest)


def check_curve(raw,digest,proof,previous,entry):
    if not __debug__:raise RuntimeError("exact checks required")
    path=HERE/entry["symbols"]
    assert hashlib.sha256(path.read_bytes()).hexdigest()==entry["sym_sha256"]
    b=Bound(raw,None,path,digest,checked=(previous,proof))
    known=set(b.known)
    facts={}
    conditional=[]
    if "main.mulFix.segments[0].windows[0].mux.s[0]" in b.sym:
        extra,facts["fixed_base"]=fixed_base(b,"main.mulFix")
        known.update(extra)
    if "main.h2bits.aliasCheck.compConstant.sout" in b.sym:
        digits=strict_bits(b,"main.h2bits",known)
        known.update(digits)
        facts["canonical_hash_bits"]=len(digits)
        known.update(doubles_ed(b,known))
        facts["edwards_doublings"]=3
        conditional.append(signature_gate(b))
    for prefix in ("main.mulAny","main.mulFix"):
        if prefix+".segments[0].bits[0].doubler.lamda" in b.sym:
            tangent_identity()
            extra,facts["variable_base"]=variable_doubles(b,prefix,known)
            known.update(extra)
            if "main.shared_key" in b.sym:
                assert b.wire(prefix+".p[0]")==b.wire("main.public_key[0]")
                assert b.wire(prefix+".out[0]")==b.wire("main.shared_key")
                b.equation(b.f("main.shared_key")-b.f(prefix+".adders[0].xout")*(1-b.f(prefix+".zeropoint.out")))
                conditional.append(dict(when="main.public_key[0] == 0",output="main.shared_key",value=0))
    if "main.ecadd[1].isInfinity" in b.sym:
        conditional.append(infinity_branch(b))
        facts["final_unequal_addition_range"]=coordinate_bounds(b)
    checked={w for w in range(b.h[0]) if b.rep[w] in known}
    remaining=[w for w in range(1,b.h[1]+1) if w not in checked]
    result=dict(raw_sha256=digest,symbols_sha256=entry["sym_sha256"],facts=facts,
                conditional=conditional,source_rows=sorted(b.rows_used),open_outputs=remaining,
                new_wires=len(checked-set(previous["known_wires"])))
    return checked,result
