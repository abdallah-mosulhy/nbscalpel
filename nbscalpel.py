#!/usr/bin/env python3
"""Find large Jupyter outputs and rescue a smaller, byte-preserving copy."""

from __future__ import annotations

import argparse
import codecs
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

__version__ = "1.0.0"
CHUNK = 256 * 1024
SPECIAL = re.compile(rb'["\\\x00-\x1f]')
SPACE = re.compile(rb"[ \t\r\n]+")
NUMBER = re.compile(rb"-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?")


@dataclass(frozen=True)
class Block:
    cell: int
    start: int  # first byte after '['
    end: int  # position of ']'
    count: int

    @property
    def saved(self) -> int:
        return self.end - self.start


class Scanner:
    """Validate JSON structure, retaining only the spans of code cell outputs."""

    def __init__(self, f: BinaryIO):
        self.f = f
        self.buf = b""
        self.base = self.i = self.cells = 0
        self.decoder = codecs.getincrementaldecoder("utf-8")()
        self.blocks: list[Block] = []

    def pos(self):
        return self.base + self.i

    def error(self, message):
        raise ValueError(f"{message} at byte {self.pos()}")

    def peek(self):
        if self.i == len(self.buf):
            self.base += self.i
            self.buf = self.f.read(CHUNK)
            self.i = 0
            self.decoder.decode(self.buf, final=not self.buf)
            if not self.buf:
                return None
        return self.buf[self.i]

    def ws(self):
        while self.peek() in (9, 10, 13, 32):
            self.i = SPACE.match(self.buf, self.i).end()

    def eat(self, char):
        if self.peek() == ord(char):
            self.i += 1
            return True
        return False

    def expect(self, char):
        if not self.eat(char):
            self.error(f"expected {char!r}")

    def string(self, capture=False):
        self.expect('"')
        # Only structural keys and cell types need decoding. Never collect
        # arbitrary source, image data or other long strings in Python.
        start = self.pos()
        raw = bytearray()
        while True:
            if self.peek() is None:
                self.error("unterminated string")
            m = SPECIAL.search(self.buf, self.i)
            end = m.start() if m else len(self.buf)
            if capture and end + self.base - start <= 256:
                raw.extend(self.buf[self.i : end])
            self.i = end
            if not m:
                continue
            if self.eat('"'):
                if capture and self.pos() - start <= 257:
                    return json.loads(b'"' + raw + b'"')
                return None
            if not self.eat("\\"):
                self.error("control character inside string")
            c = self.peek()
            if c is None or c not in b'"\\/bfnrtu':
                self.error("invalid escape")
            self.i += 1
            if capture and self.pos() - start <= 256:
                raw.extend((92, c))
            if c == 117:  # Unicode escape
                for _ in range(4):
                    c = self.peek()
                    if c is None or c not in b"0123456789ABCDEFabcdef":
                        self.error("invalid Unicode escape")
                    self.i += 1
                    if capture and self.pos() - start <= 256:
                        raw.append(c)

    def fields(self, named=False):
        self.expect("{")
        self.ws()
        if self.eat("}"):
            return
        seen = set()
        while True:
            key = self.string(named)
            if named and key is not None:
                if key in seen:
                    self.error("duplicate notebook or cell field")
                seen.add(key)
            self.ws()
            self.expect(":")
            self.ws()
            yield key
            self.ws()
            if self.eat("}"):
                return
            self.expect(",")
            self.ws()

    def array(self, read_item):
        self.expect("[")
        start = self.pos()
        count = 0
        self.ws()
        if not self.eat("]"):
            while True:
                read_item()
                count += 1
                self.ws()
                if self.eat("]"):
                    break
                self.expect(",")
                self.ws()
        return start, self.pos() - 1, count

    def value(self, depth=0):
        if depth > 128:
            self.error("JSON nesting exceeds 128 levels")
        c = self.peek()
        if c == 34:
            self.string()
        elif c == 123:
            for _ in self.fields():
                self.value(depth + 1)
        elif c == 91:
            self.array(lambda: self.value(depth + 1))
        elif c in (116, 102, 110):
            for char in {116: "true", 102: "false", 110: "null"}[c]:
                self.expect(char)
        else:
            number = bytearray()
            while (c := self.peek()) is not None and c in b"0123456789-+.Ee":
                if len(number) >= 1024:
                    self.error("number too long")
                number.append(c)
                self.i += 1
            if not NUMBER.fullmatch(number):
                self.error("invalid JSON value")

    def cell(self):
        self.cells += 1
        kind = block = None
        for key in self.fields(named=True):
            if key == "cell_type":
                kind = self.string(True)
            elif key == "outputs":
                block = Block(self.cells, *self.array(self.value))
            else:
                self.value()
        if kind not in ("code", "markdown", "raw"):
            self.error("unknown or missing cell_type")
        if kind == "code":
            if block is None:
                self.error("code cell missing outputs")
            if block.count:
                self.blocks.append(block)

    def scan(self):
        if self.peek() == 0xEF:
            for c in codecs.BOM_UTF8:
                if self.peek() != c:
                    self.error("invalid UTF-8 BOM")
                self.i += 1
        self.ws()
        found_cells = found_version = False
        for key in self.fields(named=True):
            if key == "cells":
                self.array(self.cell)
                found_cells = True
            elif key == "nbformat":
                if not self.eat("4"):
                    self.error("expected nbformat 4")
                found_version = True
            else:
                self.value()
        self.ws()
        if self.peek() is not None:
            self.error("trailing data")
        if not (found_cells and found_version):
            self.error("expected a v4 notebook with cells and nbformat")
        return sorted(self.blocks, key=lambda b: -b.saved)


def byte_count(value):
    match = re.fullmatch(r"(\d+)\s*(B|KiB|MiB|GiB|KB|MB|GB)?", value, re.IGNORECASE)
    if not match:
        raise argparse.ArgumentTypeError("use whole bytes or a size like 4MiB or 10MB")
    unit = (match[2] or "B").upper()
    return int(match[1]) * (1024 if "I" in unit else 1000) ** "BKMG".index(unit[0])


def human(n):
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024 or unit == "GiB":
            return f"{n} B" if unit == "B" else f"{n:.2f} {unit}"
        n /= 1024


def cell_ids(value):
    if not re.fullmatch(r"[1-9]\d*(,[1-9]\d*)*", value):
        raise argparse.ArgumentTypeError("use 1-based cell numbers, e.g. 2,5,7")
    return set(map(int, value.split(",")))


def plan(args, scan, size, blocks):
    specified = args.keep | (args.cells or set())
    if any(n > scan.cells for n in specified):
        raise ValueError(f"cell number out of range (notebook has {scan.cells} cells)")
    if args.keep & (args.cells or set()):
        raise ValueError("a cell cannot be both selected and protected")
    selected = []
    remaining = size
    for b in blocks:
        if b.cell in args.keep:
            continue
        if args.to is not None:
            if remaining <= args.to:
                break
        elif args.over is not None:
            if b.saved <= args.over:
                continue
        elif b.cell not in (args.cells or set()):
            continue
        selected.append(b)
        remaining -= b.saved
    if args.to is not None and remaining > args.to:
        raise ValueError(
            f"budget unreachable, {remaining} bytes would remain after clearing "
            "all eligible outputs. Check protected cells, attachments, source or widget metadata."
        )
    return selected, remaining


def signature(f):
    st = os.fstat(f.fileno())
    return st.st_size, st.st_mtime_ns


def write_copy(f, destination, selected, original):
    # Exclusive creation also protects against aliases and symlinks to the input.
    out = destination.open("xb")
    try:
        with out:
            cursor = 0
            for block in sorted(selected, key=lambda b: b.start) + [
                Block(0, original[0], original[0], 0)
            ]:
                f.seek(cursor)
                left = block.start - cursor
                while left:
                    buf = f.read(min(CHUNK, left))
                    if not buf:
                        raise ValueError("unexpected end of input while copying")
                    out.write(buf)
                    left -= len(buf)
                cursor = block.end
            if signature(f) != original:
                raise ValueError("input changed during copy")
    except BaseException:
        destination.unlink(missing_ok=True)
        raise


def report(args, scan, size, blocks, selected, remaining):
    chosen = {b.cell for b in selected}
    rows = [
        {
            "cell": b.cell,
            "outputs": b.count,
            "removable_bytes": b.saved,
            "action": "clear"
            if b.cell in chosen
            else "protect"
            if b.cell in args.keep
            else "keep",
        }
        for b in blocks
    ]
    if args.json:
        print(
            json.dumps(
                {
                    "input_bytes": size,
                    "result_bytes": remaining,
                    "cells": scan.cells,
                    "written": bool(args.out),
                    "blocks": rows,
                },
                indent=2,
            )
        )
        return
    print(f"{scan.cells} cells    {human(size)}    {len(rows)} with saved outputs")
    if rows:
        print("\n  Cell   Outputs      Removable    Plan")
        for r in rows[: args.top]:
            print(
                f"{r['cell']:6} {r['outputs']:9} {human(r['removable_bytes']):>14}    {r['action']}"
            )
        if len(rows) > args.top:
            print(f"  + {len(rows) - args.top} more (use --json for all)")
    if selected or args.out:
        print(
            f"\n{len(selected)} cells cleared in plan    {human(size - remaining)} saved"
            f"    {remaining:,} bytes remaining"
        )
    if args.out:
        print(f"Wrote {args.out}")
    else:
        print("\nPreview only. Source unchanged.")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version", action="version", version=f"nbscalpel {__version__}")
    p.add_argument("notebook", type=Path)
    choice = p.add_mutually_exclusive_group()
    choice.add_argument(
        "--to", type=byte_count, metavar="SIZE", help="fit a total size budget"
    )
    choice.add_argument(
        "--over",
        type=byte_count,
        metavar="SIZE",
        help="clear blocks saving more than SIZE",
    )
    choice.add_argument(
        "--cells", type=cell_ids, metavar="N,N", help="clear specific cells (1-based)"
    )
    p.add_argument(
        "--keep",
        type=cell_ids,
        default=set(),
        metavar="N,N",
        help="protect specified cells",
    )
    p.add_argument("--out", type=Path, help="write the plan to a new file")
    p.add_argument(
        "--top", type=int, default=10, help="number of rows in the text report"
    )
    p.add_argument(
        "--json", action="store_true", help="report all output blocks as JSON"
    )
    p.add_argument(
        "--check", type=byte_count, metavar="SIZE", help="exit 1 if input exceeds SIZE"
    )
    args = p.parse_args(argv)
    if args.top < 1:
        p.error("--top must be positive")
    if args.out and all(x is None for x in (args.to, args.cells, args.over)):
        p.error("--out requires --to, --cells or --over")
    if args.check is not None and args.out:
        p.error("--check is read-only")
    try:
        with args.notebook.open("rb") as f:
            before = signature(f)
            scan = Scanner(f)
            blocks = scan.scan()
            if signature(f) != before or scan.pos() != before[0]:
                raise ValueError("input changed during scan or is not a regular file")
            selected, remaining = plan(args, scan, before[0], blocks)
            if args.out:
                write_copy(f, args.out, selected, before)
        report(args, scan, before[0], blocks, selected, remaining)
        if args.check is not None and before[0] > args.check:
            print(f"Over budget by {before[0] - args.check} bytes", file=sys.stderr)
            return 1
        return 0
    except (OSError, ValueError) as exc:
        print(f"nbscalpel: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
