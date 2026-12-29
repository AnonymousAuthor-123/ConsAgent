import collections
from r1cs import P
def check_root(rows,h,node,known):
 n=node['width'];k=node['decomposition_width']
 if not (type(n)is int and 0<n<=512 and n%2==0 and type(k)is int and 0<k<=512 and n//2*(2**(n//2+1)-1)<2**k<P<2**n):raise ValueError('root width/range')
 if not {node['square'],node['sign']}<=known:raise ValueError('missing known square/sign')
 parent=list(range(h['wires']))
 def find(x):
  while parent[x]!=x:parent[x]=parent[parent[x]];x=parent[x]
  return x
 def poly(row,canonical=False):
  A,B,C=row;v=collections.defaultdict(int)
  for x,a in A.items():
   for y,b in B.items():
    w=tuple(sorted(find(i) if canonical else i for i in (x,y) if i))
    v[w]+=a*b
  for x,c in C.items():v[(() if not x else (find(x) if canonical else x,))]-=c
  return {k:v%P for k,v in v.items() if v%P}
 for row in rows:
  p=poly(row)
  if len(p)==2 and all(len(k)==1 for k in p) and sum(p.values())%P==0:
   x,y=[k[0] for k in p];parent[find(x)]=find(y)
 ps=[poly(row,True) for row in rows]
 def sig(p):return tuple(sorted((k,v%P) for k,v in p.items() if v%P))
 def norm(p):
  if not p:return ()
  c=pow(p[min(p)],-1,P);return sig({k:v*c for k,v in p.items()})
 idx={norm(p):i for i,p in enumerate(ps)}
 booleans=set()
 for w in range(1,h['wires']):
  w=find(w)
  if norm({(w,w):1,(w,):-1}) in idx:booleans.add(w)
 def decomp(w,n):
  w=find(w)
  for i,p in enumerate(ps):
   if (w,) not in p or len(p)!=n+1 or not all(len(k)==1 for k in p):continue
   scale=-pow(p[(w,)],-1,P);co={v*scale%P:k[0] for k,v in p.items() if k!=(w,)}
   if set(co)=={2**j for j in range(n)} and set(co.values())<=booleans:
    return i,[co[2**j] for j in range(n)]
  raise ValueError(('missing decomposition',w,n))
 defs=collections.defaultdict(list)
 for i,p in enumerate(ps):
  if len(p)>5:continue
  for k,c in p.items():
   if len(k)!=1:continue
   w=k[0]
   if any(w in kk for kk in p if kk!=k):continue
   expr={kk:-v*pow(c,-1,P)%P for kk,v in p.items() if kk!=k}
   defs[sig(expr)].append((w,i))
 xrow,bits=decomp(node['target'],node['width'])
 def comparison(ct):
  groups=[]
  for i in range(n//2):
   l,m=bits[2*i:2*i+2];a=2**i;b=2**(n//2+1)-a;c=(ct>>(2*i))&3
   pol=[{tuple(sorted((m,l))):-b,(m,):b,(l,):b},
        {tuple(sorted((m,l))):a,(l,):-a,(m,):b-a,():a},
        {tuple(sorted((m,l))):b,(m,):-a,():a},
        {tuple(sorted((m,l))):-a,():a}][c]
   matches=defs[sig(pol)]
   if not matches:raise ValueError(('missing part',i,c))
   groups.append(matches)
  for i,p in enumerate(ps):
   if len(p)!=n//2+1 or not all(len(k)==1 for k in p):continue
   selected=[[a for a in group if (a[0],) in p] for group in groups]
   if any(len(group)!=1 for group in selected):continue
   parts=[group[0][0] for group in selected];used=[group[0][1] for group in selected]
   cs={p[(w,)] for w in parts}
   if len(cs)!=1:continue
   others=[k for k in p if k[0] not in parts]
   if len(others)!=1 or (p[others[0]]+next(iter(cs)))%P:continue
   s=others[0][0];di,dbits=decomp(s,node['decomposition_width'])
   return dict(parts_rows=used,sum_row=i,decomposition_row=di,comparison_output=dbits[n//2],sout=s)
  raise ValueError('missing comparator sum')
 alias=comparison(P-1);sign=comparison((P-1)//2)
 if norm({(alias['comparison_output'],):1}) not in idx:raise ValueError('alias constraint missing')
 if find(sign['comparison_output'])!=find(node['sign']):raise ValueError('shared sign missing')
 x=find(node['target']);sq=find(node['square'])
 if norm({(x,x):1,(sq,):-1}) not in idx:raise ValueError('known value is not target square')
 return known|{node['target']}
