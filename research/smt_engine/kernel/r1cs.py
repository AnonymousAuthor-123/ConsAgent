"""Strict version-1 BN254 R1CS reader and complete witness checker."""
import struct
from pathlib import Path
P=21888242871839275222246405745257275088548364400416034343698204186575808495617

def read(path):
    data=Path(path).read_bytes()
    if len(data)<12 or struct.unpack_from('<4sI',data)!=(b'r1cs',1): raise ValueError('invalid R1CS')
    count=struct.unpack_from('<I',data,8)[0];pos=12;sections={}
    for _ in range(count):
        kind,size=struct.unpack_from('<IQ',data,pos);pos+=12
        if kind in sections or pos+size>len(data): raise ValueError('invalid section')
        sections[kind]=data[pos:pos+size];pos+=size
    if pos!=len(data) or set(sections)!={1,2,3}: raise ValueError('unsupported sections')
    h=sections[1]
    if len(h)!=64 or struct.unpack_from('<I',h)[0]!=32 or int.from_bytes(h[4:36],'little')!=P: raise ValueError('unsupported field/header')
    wires,outputs,public,private,labels,n=struct.unpack_from('<IIIIQI',h,36)
    if 1+outputs+public+private>wires or len(sections[3])!=8*wires: raise ValueError('invalid boundary')
    block=sections[2];pos=0;rows=[]
    for _ in range(n):
        row=[]
        for _ in range(3):
            length=struct.unpack_from('<I',block,pos)[0];pos+=4;terms={}
            for _ in range(length):
                if pos+36>len(block): raise ValueError('truncated term')
                wire=struct.unpack_from('<I',block,pos)[0];value=int.from_bytes(block[pos+4:pos+36],'little');pos+=36
                if wire>=wires or value>=P: raise ValueError('invalid term')
                terms[wire]=(terms.get(wire,0)+value)%P
            row.append(terms)
        rows.append(row)
    if pos!=len(block): raise ValueError('trailing constraints')
    return dict(prime=str(P),wires=wires,outputs=list(range(1,1+outputs)),inputs=list(range(1+outputs,1+outputs+public+private)),rows=n),rows

def check_pair(path,a,b):
    h,rows=read(path)
    def scalar(x):
        if type(x) is int:return x
        if isinstance(x,str) and x.isascii() and x.isdigit():return int(x)
        raise ValueError('invalid witness scalar')
    checked=[]
    for supplied in (a,b):
        if not isinstance(supplied,list) or len(supplied)!=h['wires']:raise ValueError('incomplete witness')
        w=[scalar(x) for x in supplied]
        if w[0]!=1 or any(x<0 or x>=P for x in w):raise ValueError('noncanonical witness')
        lc=lambda terms:sum(w[i]*v for i,v in terms.items())%P
        if any((lc(x)*lc(y)-lc(z))%P for x,y,z in rows):raise ValueError('violated original row')
        checked.append(w)
    a,b=checked
    if any(a[i]!=b[i] for i in h['inputs']):raise ValueError('inputs differ')
    changed=[i for i in h['outputs'] if a[i]!=b[i]]
    if not changed:raise ValueError('no different actual output')
    return dict(checked_rows_per_witness=len(rows),same_inputs=h['inputs'],different_outputs=changed),checked

def write_control(path,outputs=2,ambiguous=False):
    """Synthetic test fixture: independent boolean roots; never a dataset plan."""
    inputs=1 if ambiguous else outputs;wires=1+outputs+inputs;rows=[]
    for i in range(1,outputs+1):
        rows.append(({i:1},{i:1,0:P-1},{}))
        if not ambiguous:rows.append(({i:1},{i:1},{outputs+i:1}))
    block=bytearray()
    for row in rows:
        for lc in row:
            block+=struct.pack('<I',len(lc))
            for w,c in lc.items():block+=struct.pack('<I',w)+c.to_bytes(32,'little')
    header=struct.pack('<I',32)+P.to_bytes(32,'little')+struct.pack('<IIIIQI',wires,outputs,0,inputs,wires,len(rows))
    sections=[(1,header),(2,bytes(block)),(3,b''.join(struct.pack('<Q',i) for i in range(wires)))]
    Path(path).write_bytes(b'r1cs'+struct.pack('<II',1,3)+b''.join(struct.pack('<IQ',k,len(v))+v for k,v in sections))
