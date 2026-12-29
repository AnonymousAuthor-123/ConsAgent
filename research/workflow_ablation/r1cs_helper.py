"""Standalone original-R1CS reader for the counterexample sandbox.

Mounted into the bwrap scratch as /work/r1cs.py; it reads the read-only
/circuit.r1cs without needing any project module.
"""
import mmap
import struct

P = 21888242871839275222246405745257275088548364400416034343698204186575808495617
PREFIX = struct.Struct("<4sII")
SECTION = struct.Struct("<IQ")
HEADER = struct.Struct("<I32sIIIIQI")
U32 = struct.Struct("<I")
TERM = struct.Struct("<I32s")


class R1CS:
    def __init__(self, path="/circuit.r1cs"):
        self._file = open(path, "rb")
        self._map = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ)
        data = self._map
        magic, version, count = PREFIX.unpack_from(data)
        if (magic, version) != (b"r1cs", 1):
            raise ValueError("unsupported R1CS")
        pos = PREFIX.size
        sections = {}
        for _ in range(count):
            kind, length = SECTION.unpack_from(data, pos)
            pos += SECTION.size
            sections[kind] = (pos, length)
            pos += length
        if 1 not in sections or sections[1][1] != HEADER.size:
            raise ValueError("unexpected R1CS header")
        size, field, wires, outs, public, private, _, rows = HEADER.unpack_from(
            data, sections[1][0])
        if size != 32 or int.from_bytes(field, "little") != P:
            raise ValueError("unsupported finite field")
        self.wires, self.outputs, self.public, self.private, self.nrows = \
            wires, outs, public, private, rows
        self._start, self._length = sections[2]
        self._end = self._start + self._length
        self._offsets = []
        pos = self._start
        for _ in range(rows):
            self._offsets.append(pos)
            for _ in range(3):
                length = U32.unpack_from(data, pos)[0]
                pos += U32.size + length * TERM.size
        if pos != self._end:
            raise ValueError("inconsistent R1CS row section")

    def close(self):
        self._map.close()
        self._file.close()

    def read_row(self, row_id):
        if type(row_id) is not int or not 0 <= row_id < self.nrows:
            raise ValueError("invalid row id")
        pos = self._offsets[row_id]
        result = []
        for _ in range(3):
            length = U32.unpack_from(self._map, pos)[0]
            pos += U32.size
            end = pos + length * TERM.size
            linear = {}
            for wire, coefficient in TERM.iter_unpack(self._map[pos:end]):
                value = int.from_bytes(coefficient, "little") % P
                if value:
                    linear[wire] = (linear.get(wire, 0) + value) % P
            result.append({w: v for w, v in linear.items() if v})
            pos = end
        return tuple(result)

    def rows(self):
        for index in range(self.nrows):
            yield index, self.read_row(index)

    @staticmethod
    def evaluate(linear, assignment):
        return sum(coef * assignment[wire] for wire, coef in linear.items()) % P

    def residual(self, row, assignment):
        a, b, c = row
        return (self.evaluate(a, assignment) * self.evaluate(b, assignment)
                - self.evaluate(c, assignment)) % P

    def check(self, assignment):
        """Return (row_id, residual) for the first violation, else None."""
        if len(assignment) != self.wires:
            return ("length", len(assignment))
        if assignment[0] != 1:
            return ("wire0", assignment[0])
        for index in range(self.nrows):
            residual = self.residual(self.read_row(index), assignment)
            if residual:
                return (index, residual)
        return None

    def boundary(self):
        inputs = list(range(1 + self.outputs, 1 + self.outputs + self.public + self.private))
        outputs = list(range(1, 1 + self.outputs))
        return dict(wires=self.wires, outputs=outputs, inputs=inputs, rows=self.nrows)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
