"""Independent exact checker and UNTRUSTED candidate builder for generic steps.

Native Racket makes admissions. This checker independently reconstructs original
binary rows and checks structural certificates before Python commits evidence.
"""
import json
from collections import defaultdict,deque
from pathlib import Path
from r1cs import read,P

def polynomial(row):
 a,b,c=row;out=defaultdict(int)
 for u,x in a.items():
  for v,y in b.items():out[tuple(sorted(w for w in (u,v) if w))]+=x*y
 for w,x in c.items():out[(w,) if w else ()]-=x
 return {m:x%P for m,x in out.items() if x%P}

def validate_plan(plan,h):
 if not isinstance(plan,dict) or set(plan)!={'steps'} or not isinstance(plan['steps'],list):raise ValueError('proof must contain steps array only')
 def wire(w):
  if type(w)is not int or not 0<=w<h['wires']:raise ValueError('invalid proof wire')
 def row(w):
  if type(w)is not int or not 0<=w<h['rows']:raise ValueError('invalid proof row')
 def poly(v):
  if not isinstance(v,list):raise ValueError('polynomial terms array required')
  for t in v:
   if not isinstance(t,dict) or set(t)!={'coefficient','wires'}:raise ValueError('invalid term fields')
   c=t['coefficient']
   if not (type(c)is int and abs(c)<=9007199254740991 or isinstance(c,str) and c.lstrip('-').isascii() and c.lstrip('-').isdigit()):raise ValueError('coefficient must be exact integer string')
   if not isinstance(t['wires'],list):raise ValueError('wires array required')
   for w in t['wires']:wire(w)
 def claim(x):
  if not isinstance(x,dict) or set(x)!={'relation','left','right'} or x['relation'] not in ['eq','neq']:raise ValueError('invalid claim')
  poly(x['left']);poly(x['right'])
 for s in plan['steps']:
  if not isinstance(s,dict):raise ValueError('invalid proof step')
  kind=s.get('kind')
  required={'constant_propagation':{'kind','rows'},'canonical_root':{'kind','target','square','sign','width','decomposition_width'},'linear':{'kind','row','target'},'bits':{'kind','row','targets','boolean_rows'},'consequence':{'kind','rows','claim'},'square_exclusion':{'kind','constant','expression'},'unique':{'kind','rows','target'},'lemma':{'kind','id','premises','claim'},'apply':{'kind','lemma','substitutions','rows'}}.get(kind)
  if required is None or not required<=set(s) or set(s)-required-({'split'} if kind=='consequence' else set()):raise ValueError('unsupported proof fields')
  if kind=='canonical_root':
   for w in [s['target'],s['square'],s['sign']]:wire(w)
  if kind=='linear':row(s['row']);wire(s['target'])
  if kind=='bits':
   row(s['row'])
   if not isinstance(s['targets'],list) or not s['targets'] or len(s['targets'])!=len(set(s['targets'])) or not isinstance(s['boolean_rows'],list) or len(s['targets'])!=len(s['boolean_rows']):raise ValueError('invalid bit certificate')
   for w in s['targets']:wire(w)
   for j in s['boolean_rows']:row(j)
  if kind=='consequence':
   if not isinstance(s['rows'],list):raise ValueError('rows array required')
   for j in s['rows']:row(j)
   claim(s['claim'])
   if 'split' in s:claim(s['split'])
  if kind=='square_exclusion':poly(s['expression']);poly([{'coefficient':s['constant'],'wires':[]}])
  if kind in ('unique','apply','constant_propagation'):
   if not isinstance(s['rows'],list):raise ValueError('rows array required')
   for j in s['rows']:row(j)
  if kind=='unique':wire(s['target'])
  if kind=='lemma':
   if not isinstance(s['id'],str) or not isinstance(s['premises'],list):raise ValueError('invalid lemma schema')
   for c in s['premises']:claim(c)
   claim(s['claim'])
  if kind=='apply':
   if not isinstance(s['lemma'],str) or not isinstance(s['substitutions'],list):raise ValueError('invalid lemma application')
   seen=set()
   for m in s['substitutions']:
    if not isinstance(m,dict) or set(m)!={'wire','expression'}:raise ValueError('invalid substitution')
    wire(m['wire']);poly(m['expression'])
    if m['wire']==0 or m['wire'] in seen:raise ValueError('cannot substitute constant wire or duplicate formal')
    seen.add(m['wire'])

def check(rows,steps,initial):
 known=set(initial)
 for s in steps:
  p=polynomial(rows[s['row']]);unknown={w for m in p for w in m}-known
  if s['kind']=='linear':
   w=s['target']
   if unknown!={w} or not p.get((w,)) or any(w in m and m!=(w,) for m in p):raise ValueError('invalid linear derivation')
   known.add(w)
  elif s['kind']=='bits':
   ws=s['targets'];scale=p.get((ws[0],),0)
   if not scale or (1<<len(ws))-1>=P or not unknown<=set(ws):raise ValueError('invalid binary boundary/range')
   for j,(w,r) in enumerate(zip(ws,s['boolean_rows'])):
    b=polynomial(rows[r]);a=b.get((w,w),0)
    if not a or b!={(w,w):a,(w,):(-a)%P}:raise ValueError('invalid boolean binding')
    if p.get((w,),0)!=scale*pow(2,j,P)%P or any(w in m and m!=(w,) for m in p):raise ValueError('invalid binary weights')
   known.update(ws)
  else:raise ValueError('nonstructural step in structural receipt')
 return known

def audit(identity,receipt,plan,state):
 h,rows=read(identity['raw']);validate_plan(plan,h)
 v=json.loads(Path(receipt).read_text());st=json.loads(Path(state).read_text());steps=[s for s in plan['steps'] if s['kind'] in ('linear','bits')]
 if v['steps']!=steps or v['initial_known']!=st['known']:raise ValueError('structural receipt binding mismatch')
 if v.get('schema')=='composed/v3':
  known=set(st['known']);pending=[];prefix=Path(receipt).name.split('.')[0]
  for i,step in enumerate(plan['steps']):
   if step['kind'] in ('linear','bits'):pending.append(step);continue
   known=check(rows,pending,known);pending=[]
   if step['kind']=='unique':
    q=Path(receipt).parent/(prefix+f'.proof{i}.smt2');g=json.loads(Path(str(q)+'.receipt.json').read_text())
    if not q.exists() or not g.get('admitted') or g.get('status')!='unsat':raise ValueError('missing composed uniqueness evidence')
    known.add(step['target'])
   elif step['kind']=='constant_propagation':
    known=check_constants(rows,step['rows'],known)
   elif step['kind']=='canonical_root':
    from canonical_root import check_root
    known=check_root(rows,h,step,known)
    for j in range(4):
     q=Path(receipt).parent/(prefix+f'.proof{i}.smt2.root{j}.smt2')
     g=json.loads(Path(str(q)+'.receipt.json').read_text())
     if not q.exists() or not g.get('admitted') or g.get('status')!='unsat':raise ValueError('missing root bridge evidence')
  known=check(rows,pending,known)
 else:known=check(rows,steps,st['known'])
 if sorted(known)!=v['final_known']:raise ValueError('structural audit mismatch')

def propose_chain(path,initial):
 h,rows=read(path);ps=[polynomial(r) for r in rows];known=set(initial);bits={};incident=defaultdict(set);supports=[]
 for i,p in enumerate(ps):
  support={w for m in p for w in m};supports.append(support)
  for w in support:incident[w].add(i)
  if len(support)==1:
   w=next(iter(support));a=p.get((w,w),0)
   if a and p=={(w,w):a,(w,):(-a)%P}:bits[w]=i
 queue=deque(range(len(rows)));queued=set(queue);steps=[]
 while queue:
  i=queue.popleft();queued.discard(i);p=ps[i];u=supports[i]-known;added=set();s=None
  if len(u)==1:
   w=next(iter(u))
   if p.get((w,)) and not any(w in m and m!=(w,) for m in p):s=dict(kind='linear',row=i,target=w);added={w}
  if s is None and u and u<=bits.keys():
   ws=[w for w in supports[i] if w in bits]
   if ws and len(ws)<254 and all(not any(w in m and m!=(w,) for m in p) for w in ws):
    coefficients={p.get((w,),0):w for w in ws}
    if len(coefficients)==len(ws):
     for scale in coefficients:
      powers=[scale*pow(2,j,P)%P for j in range(len(ws))]
      if all(c in coefficients for c in powers):
       ordered=[coefficients[c] for c in powers];s=dict(kind='bits',row=i,targets=ordered,boolean_rows=[bits[w] for w in ordered]);added=set(ws)-known;break
  if s is not None:
   steps.append(s);known.update(added)
   for w in added:
    for j in incident[w]:
     if j not in queued:queued.add(j);queue.append(j)
 return dict(steps=steps,new_targets=sorted(known-set(initial)))

def check_constants(rows,ids,known):
 vals={}
 for rid in ids:
  q=defaultdict(int)
  for mon,c in polynomial(rows[rid]).items():
   rest=tuple(w for w in mon if w not in vals)
   for w in mon:
    if w in vals:c=c*vals[w]%P
   q[rest]=(q[rest]+c)%P
  q={m:c for m,c in q.items() if c}
  if not q:continue
  us={w for m in q for w in m}
  if len(us)!=1:raise ValueError('constant certificate has symbolic boundary')
  w=next(iter(us))
  if not q.get((w,)) or any(m not in [(),(w,)] for m in q):raise ValueError('constant certificate is nonlinear')
  vals[w]=-q.get((),0)*pow(q[(w,)],-1,P)%P
 return known|set(vals)
