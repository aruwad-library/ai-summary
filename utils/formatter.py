#!/usr/bin/env python3
"""Align inline comments after Ruff: python utils/align_comments.py .

Use --ruff to leave two blank lines before top-level comment blocks
and preserve other blank lines. Add --sort-imports to sort imports first.
Accept files or directories; use Ruff's file discovery and exclusions.
Align consecutive inline comments with the same indentation in Python
files and notebook code cells. Add four spaces before every inline comment,
including isolated comments, independently of alignment padding.
"""

import argparse
import io
import json
import shutil
import subprocess
import sys
import tokenize
from collections import Counter
from pathlib import Path


def tokens(source: str):
    """Yield non-whitespace tokens outside interpolated strings."""
    string_depth = 0
    for item in tokenize.generate_tokens(io.StringIO(source).readline):
        if not string_depth and item.type not in {
            tokenize.INDENT,
            tokenize.DEDENT,
            tokenize.NL,
            tokenize.NEWLINE,
        }:
            yield item
        kind = tokenize.tok_name[item.type]
        if kind in {"FSTRING_START", "TSTRING_START"}:
            string_depth += 1
        elif kind in {"FSTRING_END", "TSTRING_END"}:
            string_depth -= 1


def comments(source: str):
    return (
        item for item in tokens(source) if item.type == tokenize.COMMENT
    )


def restore_blank_lines(before: str, after: str) -> str:
    """Preserve gaps except before top-level comment blocks."""

    def spacing(source):
        lines = io.StringIO(source).readlines()
        seen = Counter()
        for item in tokens(source):
            row, column = item.start
            starts_line = not item.line[:column].strip()
            # Match tokens across line wrapping and changes in spacing or quotes.
            key = item.exact_type
            if starts_line and item.string in {"from", "import"}:
                key = "import statement"
            elif item.type == tokenize.NAME:
                key = item.string
            elif item.type == tokenize.COMMENT:
                key = "#" + item.string[1:].strip()
            seen[key] += 1
            if not starts_line:
                continue
            start = row - 1
            while start > 0 and not lines[start - 1].strip():
                start -= 1
            yield (key, seen[key]), item, row - 1 - start

    old = {key: count for key, _, count in spacing(before)}
    lines = io.StringIO(after).readlines()
    newline = "\r\n" if "\r\n" in after else "\n"
    for key, item, current in reversed(list(spacing(after))):
        row, column = item.start
        start = row - 1 - current
        count = old.get(key, current)
        if (
            item.type == tokenize.COMMENT
            and column == 0
            and start > 0
            and (count or not lines[start - 1].startswith("#"))
        ):
            count = 2
        if count != current:
            lines[start : row - 1] = [newline] * count
    return "".join(lines)


def align_comments(
    source: str, gap: str = "    ", before: str | None = None
) -> str:
    if before is not None:
        source = restore_blank_lines(before, source)
    lines = io.StringIO(source).readlines()
    groups = []
    previous = None

    for item in comments(source):
        row, column = item.start
        code = lines[row - 1][:column].rstrip(" \t")
        if not code.strip():
            continue
        indent = len(code) - len(code.lstrip(" \t"))
        if previous != (row - 1, indent):
            groups.append([])
        groups[-1].append((row - 1, column, code))
        previous = (row, indent)

    for group in groups:
        width = max(len(code) for _, _, code in group)
        for row, column, code in group:
            lines[row] = code.ljust(width) + gap + lines[row][column:]
    return "".join(lines)


def align_notebook(
    source: str, gap: str = "    ", before: str | None = None
) -> str:
    notebook = json.loads(source)
    previous_cells = (
        json.loads(before)["cells"] if before is not None else None
    )
    changed = False
    for index, cell in enumerate(notebook["cells"]):
        if cell["cell_type"] != "code":
            continue
        original = "".join(cell["source"])
        if original.lstrip().startswith("%%"):
            continue
        previous = (
            "".join(previous_cells[index]["source"])
            if previous_cells is not None
            else None
        )
        aligned = align_comments(original, gap, previous)
        if aligned != original:
            cell["source"] = (
                aligned
                if isinstance(cell["source"], str)
                else aligned.splitlines(keepends=True)
            )
            changed = True
    if not changed:
        return source
    return json.dumps(notebook, ensure_ascii=False, indent=1) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="+", help="files or directories")
    parser.add_argument(
        "--ruff",
        action="store_true",
        help="format with Ruff, keeping two blank lines before top-level comment blocks",
    )
    parser.add_argument(
        "--sort-imports", action="store_true", help="sort imports first"
    )
    parser.add_argument(
        "--gap",
        type=int,
        default=4,
        help="spaces before comments (default: 4)",
    )
    args = parser.parse_args()
    if args.sort_imports and not args.ruff:
        parser.error("--sort-imports requires --ruff")
    if args.gap < 2:
        parser.error("--gap must be at least 2")
    gap = " " * args.gap

    try:
        paths = [
            str(Path(path).resolve(strict=True)) for path in args.paths
        ]
        ruff = (
            ["ruff"]
            if shutil.which("ruff")
            else [sys.executable, "-m", "ruff"]
        )
        result = subprocess.run(
            [*ruff, "check", "--show-files", *paths],
            capture_output=True,
            encoding="utf-8",
            check=True,
        )
        files = [
            Path(filename)
            for filename in result.stdout.splitlines()
            if Path(filename).suffix in {".py", ".pyi", ".ipynb"}
        ]
        snapshots = (
            {path: path.read_bytes() for path in files}
            if args.ruff
            else {}
        )
        if args.sort_imports:
            subprocess.run(
                [*ruff, "check", "--select", "I", "--fix", *paths],
                check=True,
            )
        if args.ruff:
            subprocess.run([*ruff, "format", *paths], check=True)

        for path in files:
            original = path.read_bytes()
            encoding, _ = tokenize.detect_encoding(
                io.BytesIO(original).readline
            )
            source = original.decode(encoding)
            align = (
                align_notebook
                if path.suffix == ".ipynb"
                else align_comments
            )
            before = (
                snapshots[path].decode(encoding) if args.ruff else None
            )
            updated = align(source, gap, before).encode(encoding)
            if updated != original:
                path.write_bytes(updated)
                print(f"Aligned: {path}")
    except subprocess.CalledProcessError as exc:
        parser.exit(2, f"align_comments: {exc.stderr or str(exc)}\n")
    except (
        OSError,
        UnicodeError,
        SyntaxError,
        tokenize.TokenError,
        ValueError,
    ) as exc:
        parser.exit(2, f"align_comments: {exc}\n")


if __name__ == "__main__":
    main()
