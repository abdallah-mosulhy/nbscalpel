"""Write a valid synthetic notebook in chunks to exercise the CLI at real sizes."""

import argparse
from pathlib import Path


def create(path, mib):
    with path.open("xb") as f:
        f.write(b"""{
 "nbformat": 4, "nbformat_minor": 5, "metadata": {},
 "cells": [
  {"id": "intro", "cell_type": "markdown", "metadata": {}, "source": "# Sensor log"},
  {"id": "summary", "cell_type": "code", "execution_count": 1, "metadata": {},
   "source": "print('42 sensors')",
   "outputs": [{"name":"stdout","output_type":"stream","text":"42 sensors\\n"}]},
  {"id": "debug", "cell_type": "code", "execution_count": 2, "metadata": {},
   "source": "print('x' * """)
        f.write(str(mib * 1024**2).encode())
        f.write(b''')", "outputs": [{"name":"stdout","output_type":"stream","text":"''')
        chunk = b"x" * (1024**2)
        for _ in range(mib):
            f.write(chunk)
        f.write(b"""\\n"}]}
 ]
}
""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--mib", type=int, default=8)
    args = parser.parse_args()
    if args.mib < 1:
        parser.error("use a positive size")
    create(args.path, args.mib)
