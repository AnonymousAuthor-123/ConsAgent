"""Typed proof obligations. Proposals never carry an acceptance verdict."""
from dataclasses import dataclass,asdict

@dataclass(frozen=True)
class Obligation:
    id:str
    kind:str
    circuit_sha256:str
    target:int
    status:str='OPEN'
    def json(self):return asdict(self)

def action(value,header):
    required={'operation','target','rows','budget_ms','backend'}
    if not isinstance(value,dict) or not required<=set(value) or set(value)-required-{'intervals','projection','proof','difference'}:raise ValueError('invalid action fields')
    if value['operation'] not in ('slice','integer_slice','derive'):raise ValueError('unimplemented proof operation')
    if type(value['target']) is not int or not 0<value['target']<header['wires']:raise ValueError('invalid target')
    if 'difference' in value:
        if value['operation']!='slice' or not isinstance(value['difference'],list) or not value['difference']:raise ValueError('difference requires slice and wire list')
        if len(set(value['difference']))!=len(value['difference']) or any(type(w)is not int or not 0<w<header['wires'] for w in value['difference']):raise ValueError('invalid difference binding')
    rows=value['rows']
    if not isinstance(rows,list) or not rows or len(set(rows))!=len(rows) or any(type(i)is not int or not 0<=i<header['rows'] for i in rows):raise ValueError('invalid original rows')
    if type(value['budget_ms']) is not int or not 0<value['budget_ms']<=1200000:raise ValueError('invalid query budget')
    if value['backend'] not in ('gb','split'):raise ValueError('invalid backend')
    if 'intervals' in value:
        if value['operation']!='integer_slice' or not isinstance(value['intervals'],list):raise ValueError('invalid interval operation')
        for claim in value['intervals']:
            if not isinstance(claim,dict) or set(claim)!={'row','wire','new'}:raise ValueError('invalid interval claim')
            if type(claim['row']) is not int or not 0<=claim['row']<header['rows']:raise ValueError('invalid bound row')
            if type(claim['wire']) is not int or not 0<=claim['wire']<header['wires']:raise ValueError('invalid bound wire')
            b=claim['new']
            if not isinstance(b,list) or len(b)!=2 or any(type(n)is not int for n in b) or not 0<=b[0]<=b[1]<int(header['prime']):raise ValueError('invalid bound interval')
    if 'projection' in value:
        m=value['projection']
        if value['operation']!='integer_slice' or not isinstance(m,dict) or set(m)!={'divisor','remainder'}:raise ValueError('invalid projection mapping')
        if any(type(w)is not int or not 0<w<header['wires'] or w==value['target'] for w in m.values()):raise ValueError('invalid projection wire')
    if value['operation']=='derive':
        if set(value)-required!={'proof'}:raise ValueError('derive requires proof only; interval/projection fields do not apply')
        from structural import validate_plan
        validate_plan(value['proof'],header)
    elif 'proof' in value:raise ValueError('proof requires derive operation')
    return dict(value,rows=sorted(rows))
