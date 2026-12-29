"""Read version-1 R1CS over the Circom BN254 scalar field."""
import struct
from pathlib import Path

P = 21888242871839275222246405745257275088548364400416034343698204186575808495617


def read_r1cs(path):
    data = memoryview(Path(path).read_bytes())
    magic, version, count = struct.unpack_from('<4sII', data)
    if (magic, version) != (b'r1cs', 1):
        raise ValueError('unsupported R1CS')
    sections = {}
    pos = 12
    for _ in range(count):
        kind, size = struct.unpack_from('<IQ', data, pos)
        pos += 12
        if kind in sections or pos + size > len(data):
            raise ValueError('invalid section boundaries')
        sections[kind] = data[pos:pos+size]
        pos += size
    if pos != len(data) or set(sections) != {1, 2, 3}:
        raise ValueError('unexpected sections')
    h = sections[1]
    size, = struct.unpack_from('<I', h)
    if size != 32 or int.from_bytes(h[4:36], 'little') != P:
        raise ValueError('unexpected field')
    wires, outs, pubs, privs, labels, n = struct.unpack_from('<IIIIQI', h, 36)
    if 1 + outs + pubs + privs > wires or len(h) != 64:
        raise ValueError('invalid header')
    block = sections[2]
    i = 0
    rows = []
    for _ in range(n):
        row = []
        for _ in range(3):
            k, = struct.unpack_from('<I', block, i)
            i += 4
            lc = {}
            for _ in range(k):
                w, = struct.unpack_from('<I', block, i)
                v = int.from_bytes(block[i+4:i+36], 'little')
                if w >= wires or v >= P or i+36 > len(block):
                    raise ValueError('invalid term')
                lc[w] = (lc.get(w, 0) + v) % P
                i += 36
            row.append({w:v for w,v in lc.items() if v})
        rows.append(tuple(row))
    if i != len(block):
        raise ValueError('unexpected constraint data')
    return (wires, outs, pubs, privs), rows
