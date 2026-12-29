"""Read original BN254 R1CS v1 rows without materializing the full constraint graph."""
from array import array
import mmap
import os
from pathlib import Path
import struct


P = 21888242871839275222246405745257275088548364400416034343698204186575808495617
PREFIX = struct.Struct("<4sII")
SECTION = struct.Struct("<IQ")
HEADER = struct.Struct("<I32sIIIIQI")
U32 = struct.Struct("<I")
TERM = struct.Struct("<I32s")


def check_limit(limit):
    if limit is not None and (type(limit) is not int or limit < 0):
        raise ValueError("limit must be a nonnegative integer or None")


class IndexedR1CS:
    """Offsets refer to the read-only mapped file. Wire and row numbering is original."""

    def __init__(self, path, watch=(), limit=64):
        check_limit(limit)
        self.path = Path(path)
        self._file = self.path.open("rb")
        self._map = None
        self._hits = {}
        try:
            self._stamp = self._stat()
            if self._stamp[0] < PREFIX.size:
                raise ValueError("truncated R1CS prefix")
            self._map = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ)
            self._header()
            watch = self._wires(watch)
            # Large files can place the constraint block beyond the 32-bit offset range.
            self._offsets = array("I" if self._end <= 0xffffffff else "Q")
            self._scan(watch, limit, build=True)
        except BaseException:
            self.close()
            raise

    def _stat(self):
        stat = os.fstat(self._file.fileno())
        return (stat.st_size, stat.st_mtime_ns)

    def _unchanged(self):
        if self._map is None:
            raise ValueError("R1CS is closed")
        if self._stat() != self._stamp:
            raise ValueError("indexed R1CS changed during this session")

    def _header(self):
        data = self._map
        magic, version, count = PREFIX.unpack_from(data)
        if (magic, version, count) != (b"r1cs", 1, 3):
            raise ValueError("expected original three-section R1CS v1")
        pos = PREFIX.size
        sections = {}
        for _ in range(count):
            if pos + SECTION.size > len(data):
                raise ValueError("truncated section header")
            kind, length = SECTION.unpack_from(data, pos)
            pos += SECTION.size
            if kind in sections or pos+length > len(data):
                raise ValueError("invalid section boundary")
            sections[kind] = pos, length
            pos += length
        if pos != len(data) or set(sections) != {1, 2, 3} or sections[1][1] != HEADER.size:
            raise ValueError("unexpected R1CS sections or header size")
        size, field, n, outs, public, private, _, rows = HEADER.unpack_from(data, sections[1][0])
        if size != 32 or int.from_bytes(field, "little") != P:
            raise ValueError("unsupported finite field")
        if 1+outs+public+private > n or sections[3][1] != 8*n:
            raise ValueError("inconsistent wire, input or output count")
        self.header = n, outs, public, private
        self.nrows = rows
        self._start, length = sections[2]
        self._end = self._start + length
        if rows > length // (3*U32.size):
            raise ValueError("truncated constraint rows")

    def _wires(self, wires):
        wires = tuple(wires)
        if any(type(w) is not int or not 0 <= w < self.header[0] for w in wires):
            raise ValueError("invalid wire ID")
        return set(wires)

    def _scan(self, wanted, limit, build):
        totals = {w:0 for w in wanted}
        matches = {w:array("I") for w in wanted}
        count = self.header[0]
        pos = self._start
        with memoryview(self._map) as data:
            for i in range(self.nrows):
                if build:
                    self._offsets.append(pos)
                touched = None
                for _ in range(3):
                    if pos + U32.size > self._end:
                        raise ValueError("truncated linear combination")
                    length, = U32.unpack_from(data, pos)
                    pos += U32.size
                    end = pos + length * TERM.size
                    if end > self._end:
                        raise ValueError("linear combination exceeds constraint section")
                    if length:
                        sums = None
                        for wire, coefficient in TERM.iter_unpack(data[pos:end]):
                            if build or wire in wanted:
                                value = int.from_bytes(coefficient, "little")
                                if wire >= count or value >= P:
                                    raise ValueError("invalid wire or finite-field coefficient")
                                if value and wire in wanted:
                                    if sums is None:
                                        sums = {}
                                    sums[wire] = (sums.get(wire, 0) + value) % P
                        if sums:
                            if touched is None:
                                touched = set()
                            touched.update(w for w,v in sums.items() if v)
                    pos = end
                if touched:
                    for w in touched:
                        totals[w] += 1
                        if limit is None or len(matches[w]) < limit:
                            matches[w].append(i)
        if pos != self._end:
            raise ValueError("extra bytes in original constraint section")
        self._unchanged()
        for w in wanted:
            self._hits[w] = totals[w], matches[w]

    def __len__(self):
        return self.nrows

    def read(self, row_id):
        self._unchanged()
        if type(row_id) is not int or not 0 <= row_id < self.nrows:
            raise ValueError("invalid original row ID")
        pos = self._offsets[row_id]
        row = []
        with memoryview(self._map) as data:
            for _ in range(3):
                length, = U32.unpack_from(data, pos)
                pos += U32.size
                end = pos + length * TERM.size
                lc = {}
                for w, coefficient in TERM.iter_unpack(data[pos:end]):
                    value = int.from_bytes(coefficient, "little")
                    if w >= self.header[0] or value >= P:
                        raise ValueError("invalid wire or finite-field coefficient")
                    lc[w] = (lc.get(w, 0) + value) % P
                row.append({w:v for w,v in lc.items() if v})
                pos = end
        return tuple(row)

    def incident(self, wires, limit=64):
        """Return exact per-wire row counts and at most limit IDs in original order."""
        check_limit(limit)
        self._unchanged()
        requested = self._wires(wires)
        missing = set()
        for w in requested:
            if w not in self._hits:
                missing.add(w)
            else:
                total, cached = self._hits[w]
                need = total if limit is None else min(limit, total)
                if len(cached) < need:
                    missing.add(w)
        if missing:
            self._scan(missing, limit, build=False)
        result = {}
        for w in sorted(requested):
            total, cached = self._hits[w]
            ids = list(cached if limit is None else cached[:limit])
            result[w] = dict(rows=ids, total=total, truncated=len(ids) < total)
        return result

    def close(self):
        if self._map is not None:
            self._map.close()
            self._map = None
        self._file.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
