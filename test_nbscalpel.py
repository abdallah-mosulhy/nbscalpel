import codecs
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import nbscalpel as nb


def code(text):
    return {
        "outputs": [{"output_type": "stream", "name": "stdout", "text": text}],
        "cell_type": "code",
        "metadata": {"outputs": ["untouched"]},
        "source": "print(42)",
        "execution_count": 7,
    }


class TestRescue(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name, "original file.ipynb")
        self.dst = Path(tmp.name, "smaller.ipynb")
        self.data = {
            "metadata": {"widgets": {"outputs": ["keep"]}},
            "cells": [
                {
                    "cell_type": "markdown",
                    "source": "ملاحظات",
                    "attachments": {"a": {}},
                },
                code(']}"\\\t\n😺'),
                code("x" * 1000),
                code("z" * 200),
            ],
            "nbformat": 4,
            "nbformat_minor": 2,
        }
        self.raw = (
            codecs.BOM_UTF8
            + json.dumps(self.data, ensure_ascii=False, indent=1)
            .replace("\n", "\r\n")
            .encode()
        )
        self.src.write_bytes(self.raw)

    def cli(self, *args, status=0):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = nb.main([str(self.src), *map(str, args)])
        self.assertEqual(result, status, err.getvalue())
        return out.getvalue()

    def test_preview(self):
        report = json.loads(self.cli("--to", len(self.raw) - 900, "--json"))
        self.assertEqual([b["cell"] for b in report["blocks"]], [3, 4, 2])
        self.assertEqual(
            [b["action"] for b in report["blocks"]], ["clear", "keep", "keep"]
        )
        self.assertNotIn("print", str(report))
        self.assertEqual(self.src.read_bytes(), self.raw)
        self.assertFalse(report["written"])

    def test_budget_uses_fewest_cells(self):
        budget = len(self.raw) - 1250
        report = json.loads(self.cli("--to", budget, "--out", self.dst, "--json"))
        self.assertLessEqual(report["result_bytes"], budget)
        self.assertEqual(self.dst.stat().st_size, report["result_bytes"])
        self.data["cells"][2]["outputs"] = []
        self.data["cells"][3]["outputs"] = []
        self.assertEqual(json.loads(self.dst.read_bytes()), self.data)

    def test_exact_splice_and_protection(self):
        self.cli("--over", 0, "--keep", "3,4", "--out", self.dst)
        first = self.raw.index(b'"outputs": [', self.raw.index(b'"cells"')) + len(
            b'"outputs": ['
        )
        last = self.raw.index(b'],\r\n   "cell_type"', first)
        self.assertEqual(self.dst.read_bytes(), self.raw[:first] + self.raw[last:])
        self.assertEqual(self.src.read_bytes(), self.raw)

    def test_skips_noop(self):
        self.cli("--to", len(self.raw), "--out", self.dst)
        self.assertEqual(self.dst.read_bytes(), self.raw)

    def test_exclusive(self):
        for path in (self.src, self.dst):
            if path == self.dst:
                path.write_bytes(self.raw)
            self.cli("--cells", "2", "--out", path, status=2)
            self.assertEqual(path.read_bytes(), self.raw)

    def test_impossible(self):
        self.cli("--to", 8, "--out", self.dst, status=2)
        self.assertFalse(self.dst.exists())
        self.cli("--to", len(self.raw) - 800, "--keep", 3, status=2)

    def test_check(self):
        self.cli("--check", len(self.raw))
        self.cli("--check", len(self.raw) - 1, status=1)

    def test_invalid_selection(self):
        self.cli("--cells", "2", "--keep", "2", status=2)
        self.cli("--cells", "9", status=2)

    def test_units(self):
        self.assertEqual(nb.byte_count("2mb"), 2000000)
        self.assertEqual(nb.byte_count("2 MiB"), 2097152)
        self.assertEqual(nb.byte_count("50"), 50)

    def test_every_chunk_boundary(self):
        self.raw = self.raw.replace(b'"outputs"', b'"out\\u0070uts"')
        self.src.write_bytes(self.raw)
        for chunk in (1, 2, 3, 7, 13, 28, 101, 511):
            with self.subTest(chunk=chunk), patch.object(nb, "CHUNK", chunk):
                self.assertEqual(len(json.loads(self.cli("--json"))["blocks"]), 3)

    def test_multiple_and_empty(self):
        self.data["cells"][1]["outputs"].append({"data": ["a", False, 0.1, None, True]})
        self.data["cells"][2]["outputs"] = []
        self.src.write_text(json.dumps(self.data), encoding="utf8")
        rows = json.loads(self.cli("--json"))["blocks"]
        self.assertEqual({r["cell"]: r["outputs"] for r in rows}, {2: 2, 4: 1})

    def test_refuses_bad_inputs_before_write(self):
        for raw in (
            self.raw[:-5],
            self.raw + b"x",
            b"{}",
            b"\xff",
            b'{"cells": [], "nbformat": 3}',
            b'{"cells": [], "nbformat": 4, "cells": []}',
            b'{"cells": [], "nbformat": 4, "x": [1,]}',
            b'{"cells": [], "nbformat": 4, "x": 01}',
            b'{"cells": [], "nbformat": 4, "x": "\\z"}',
            b'{"cells": [], "nbformat": 4, "x": "\\u00xy"}',
            b'{"cells": [{"cell_type":"code"}],"nbformat":4}',
            b'{"cells": [{"cell_type":"code","outputs":{}}],"nbformat":4}',
        ):
            self.src.write_bytes(raw)
            self.cli("--over", 0, "--out", self.dst, status=2)
            self.assertFalse(self.dst.exists())


if __name__ == "__main__":
    unittest.main()
