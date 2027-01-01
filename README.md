# nbscalpel · Jupyter notebook output cleanup

**A notebook too big to open?** Find the cells that made it huge and save a smaller copy. Give nbscalpel a file size limit and it clears the **fewest eligible cells** needed to fit.

[**Try the browser example ↗**](https://abdallah-mosulhy.github.io/kitfold-html/examples.html#nbscalpel) · [Downloads](https://github.com/abdallah-mosulhy/nbscalpel/releases/latest) · No sign-in

[![900 KB + 200 KB → Recover 800 KB → Clear one output](walkthrough.gif)](https://abdallah-mosulhy.github.io/kitfold-html/examples.html#nbscalpel)

Python 3.10+ · Standard library only · Offline · [العربية](README_AR.md)

```console
$ python nbscalpel.py sensors.ipynb --to 1MiB
3 cells    8.00 MiB    2 with saved outputs

  Cell   Outputs      Removable    Plan
     3         1       8.00 MiB    clear
     2         1           62 B    keep

1 cells cleared in plan    8.00 MiB saved    483 bytes remaining

Preview only. Source unchanged.
```

## Rescue a notebook

Download [nbscalpel.py](https://raw.githubusercontent.com/abdallah-mosulhy/nbscalpel/main/nbscalpel.py) or [view the source](nbscalpel.py). Run it in the directory where you saved it.

```sh
python nbscalpel.py analysis.ipynb
python nbscalpel.py analysis.ipynb --to 10MiB --keep 2,8
python nbscalpel.py analysis.ipynb --to 10MiB --keep 2,8 --out rescue.ipynb
```

The first command ranks saved output blocks. The second previews the plan while protecting two cells. The third creates a new file. **The source stays untouched.** Close other editors while writing a copy. Cell numbers start at 1 and include Markdown and raw cells. Ignore the execution counts shown as `In [42]`.

Prefer an installed command? From the cloned repository, run `python -m pip install .` and use `nbscalpel` in place of `python nbscalpel.py`.

## Choose what to clear

| Goal | Arguments |
| --- | --- |
| Fit the whole file into 5 decimal MB | `--to 5MB` |
| Clear each cell whose outputs would save over 512 KiB | `--over 512KiB` |
| Target just cells 3 and 12 | `--cells 3,12` |
| Preserve the final plot in cell 23 | `--to 8MiB --keep 23` |
| List every block with exact byte counts for a script | `--json` |
| Fail CI if the input exceeds 10 MiB | `--check 10MiB` |

Choose one of `--to`, `--over` and `--cells`. Add `--out new.ipynb` when ready. Existing paths are refused. Sizes accept whole bytes, KB/MB/GB or KiB/MiB/GiB. Reports show the top 10 blocks by default. Use `--top 30` to see more.

Exit 0 means success, 1 means the input exceeded `--check`, and 2 means invalid input, an impossible budget or an I/O problem. An impossible budget creates no output file.

## What changes on disk?

The scanner reads chunks of UTF-8, tracks each top-level code cell's `outputs` array and sorts the removable byte spans by size. It then copies the original bytes around the selected spans into a new file. Only the interiors of those arrays are removed. Even line endings, escape sequences, execution counts, metadata and unselected outputs survive unchanged.

For a fixed number of cells, picking the largest blocks frees the most bytes. Stopping as soon as the budget fits therefore minimizes the number of cleared cells. A single large block can overshoot the goal. Use `--keep` to protect important results.

- Supports [nbformat 4](https://nbformat.readthedocs.io/en/latest/format_description.html) JSON notebooks. Checks syntax and core structure. Full schema validation and repair of truncated JSON are outside its scope.
- Memory grows with the number of cells and nesting depth. The scanner reads 256 KiB chunks and skips large strings without materializing them. It limits JSON nesting to 128 inside a value and numeric literals to 1024 bytes.
- Attachments, widget state and large source cells can keep a file over budget. Clearing an entire output block also removes small results stored in that same cell.
- This is a size tool. Source, metadata and retained outputs can still contain sensitive content. Review the copy before sharing.

## Reproduce the demo

```sh
python make_demo.py sensors.ipynb
python nbscalpel.py sensors.ipynb --to 1MiB
python -m unittest -v
```

For a stress test, use `python make_demo.py big.ipynb --mib 1024` with at least 1.1 GB free. The generator writes a repeated character stream alongside a short summary. In a local Windows test on Python 3.13, trimming this synthetic 1,073,742,362-byte file to a 1 MiB budget produced a 486-byte notebook. The summary survived and the copy passed `nbformat.validate`. Your results depend on the input.

Bug reports with tiny synthetic examples are welcome. Please leave private notebooks out of public issues.

[MIT License](LICENSE)

## Related tools

- [Parquet Heads](https://github.com/abdallah-mosulhy/parquet-heads) — See which columns disappear when the first input file changes.
- [CSV Witness](https://github.com/abdallah-mosulhy/duckdb-csv-witness) — See which records DuckDB skipped and which values changed.
