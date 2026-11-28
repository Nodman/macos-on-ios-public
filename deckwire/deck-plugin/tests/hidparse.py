"""A small HID report descriptor parser (HID 1.11, section 6.2.2), for the tests.

It lays out every report field (report kind, report ID, bit offset, size, count, usages,
logical range, flags) so tests can check both the report sizes and that the bytes the
code writes decode to the values meant.
"""
from dataclasses import dataclass, field

MAIN_INPUT, MAIN_OUTPUT, MAIN_FEATURE, MAIN_COLLECTION, MAIN_END = 0x8, 0x9, 0xB, 0xA, 0xC
KINDS = {MAIN_INPUT: "input", MAIN_OUTPUT: "output", MAIN_FEATURE: "feature"}


@dataclass
class Field:
    kind: str
    report_id: int
    bit_offset: int     # from the start of the report data (after the report ID)
    size: int
    count: int
    flags: int
    usage_page: int
    usages: list[int]   # extended usages (page << 16 | id)
    usage_min: int | None
    usage_max: int | None
    logical_min: int
    logical_max: int

    @property
    def constant(self) -> bool:
        return bool(self.flags & 0x01)

    @property
    def variable(self) -> bool:
        return bool(self.flags & 0x02)

    @property
    def relative(self) -> bool:
        return bool(self.flags & 0x04)

    @property
    def signed(self) -> bool:
        return self.logical_min < 0

    def usage(self, i: int) -> int | None:
        if self.usages:
            return self.usages[min(i, len(self.usages) - 1)]
        if self.usage_min is not None:
            return self.usage_min + i
        return None


@dataclass
class Descriptor:
    fields: list[Field] = field(default_factory=list)
    collections: list[int] = field(default_factory=list)  # collection types, in order
    uses_report_ids: bool = False

    def reports(self, kind: str) -> dict[int, int]:
        """report ID -> data size in bits (without the ID byte)."""
        bits: dict[int, int] = {}
        for f in self.fields:
            if f.kind == kind:
                bits[f.report_id] = bits.get(f.report_id, 0) + f.size * f.count
        return bits

    def report_bytes(self, kind: str) -> dict[int, int]:
        """report ID -> size on the wire in bytes, including the report ID byte if used."""
        out = {}
        for rid, bits in self.reports(kind).items():
            assert bits % 8 == 0, f"{kind} report {rid} is {bits} bits, not whole bytes"
            out[rid] = bits // 8 + (1 if self.uses_report_ids else 0)
        return out

    def fields_of(self, kind: str, report_id: int) -> list[Field]:
        return [f for f in self.fields if f.kind == kind and f.report_id == report_id]

    def find(self, kind: str, report_id: int, usage: int) -> tuple[Field, int]:
        """(field, index in it) carrying an extended usage."""
        for f in self.fields_of(kind, report_id):
            for i in range(f.count):
                if f.usage(i) == usage:
                    return f, i
            if (not f.variable and f.usage_min is not None
                    and f.usage_min <= usage <= f.usage_max):
                return f, 0
        raise KeyError(f"usage {usage:#x} not in {kind} report {report_id}")

    def decode(self, kind: str, report: bytes, usage: int) -> int:
        """The value of a variable field's usage in a report (report ID byte included)."""
        rid = report[0] if self.uses_report_ids else 0
        data = report[1:] if self.uses_report_ids else report
        f, i = self.find(kind, rid, usage)
        start = f.bit_offset + i * f.size
        raw = int.from_bytes(data, "little") >> start & ((1 << f.size) - 1)
        if f.signed and raw & (1 << (f.size - 1)):
            raw -= 1 << f.size
        return raw


def _signed(value: bytes) -> int:
    return int.from_bytes(value, "little", signed=True) if value else 0


def _unsigned(value: bytes) -> int:
    return int.from_bytes(value, "little") if value else 0


def parse(desc: bytes) -> Descriptor:
    out = Descriptor()
    g = {"page": 0, "lmin": 0, "lmax": 0, "size": 0, "count": 0, "id": 0}
    stack = []
    local: dict = {"usages": [], "min": None, "max": None}  # (value, item size) pairs
    offsets: dict[tuple[str, int], int] = {}
    depth = 0

    def ext(usage):
        """A local usage as an extended usage: a 4-byte usage already carries its page."""
        if usage is None:
            return None
        value, size = usage
        return value if size == 4 else (g["page"] << 16) | value

    i = 0
    while i < len(desc):
        prefix = desc[i]
        if prefix == 0xFE:  # long item
            i += 3 + desc[i + 1]
            continue
        size = (0, 1, 2, 4)[prefix & 0x3]
        kind, tag = (prefix >> 2) & 0x3, prefix >> 4
        value = desc[i + 1:i + 1 + size]
        assert len(value) == size, f"truncated item at {i}"
        i += 1 + size
        if kind == 0:  # main
            if tag in KINDS:
                key = (KINDS[tag], g["id"])
                start = offsets.get(key, 0)
                out.fields.append(Field(
                    kind=KINDS[tag], report_id=g["id"], bit_offset=start, size=g["size"],
                    count=g["count"], flags=_unsigned(value), usage_page=g["page"],
                    usages=[ext(u) for u in local["usages"]],
                    usage_min=ext(local["min"]), usage_max=ext(local["max"]),
                    logical_min=g["lmin"], logical_max=g["lmax"]))
                offsets[key] = start + g["size"] * g["count"]
            elif tag == MAIN_COLLECTION:
                depth += 1
                out.collections.append(_unsigned(value))
            elif tag == MAIN_END:
                depth -= 1
                assert depth >= 0, "End Collection without Collection"
            local = {"usages": [], "min": None, "max": None}
        elif kind == 1:  # global
            if tag == 0x0:
                g["page"] = _unsigned(value)
            elif tag == 0x1:
                g["lmin"] = _signed(value)
            elif tag == 0x2:
                # Logical Maximum is signed only when the minimum is negative
                g["lmax"] = _signed(value) if g["lmin"] < 0 else _unsigned(value)
            elif tag == 0x7:
                g["size"] = _unsigned(value)
            elif tag == 0x8:
                g["id"] = _unsigned(value)
                assert g["id"] != 0, "report ID 0 is reserved"
                out.uses_report_ids = True
            elif tag == 0x9:
                g["count"] = _unsigned(value)
            elif tag == 0xA:
                stack.append(dict(g))
            elif tag == 0xB:
                g = stack.pop()
        elif kind == 2:  # local
            item = (_unsigned(value), size)
            if tag == 0x0:
                local["usages"].append(item)
            elif tag == 0x1:
                local["min"] = item
            elif tag == 0x2:
                local["max"] = item
    assert depth == 0, "unbalanced collections"
    return out
