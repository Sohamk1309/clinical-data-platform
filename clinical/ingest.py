"""Step 1. Load the four CSV files as plain text, so one bad value can never stop the run.

Every row keeps its row number in the source file, so a rejected row can be traced later.
"""
from __future__ import annotations

import csv
from pathlib import Path

import duckdb

from .config import BLANK_WORDS, FILES

csv.field_size_limit(10_000_000)


class InputError(Exception):
    """The folder itself is unusable (missing file or column), so the run stops with a clear message."""


def load_folder(con: duckdb.DuckDBPyConnection, data_dir: Path, work_dir: Path) -> dict:
    """Create raw_<file> tables plus the empty `rejected` log. Returns rows read per file."""
    con.execute("CREATE TABLE rejected (file VARCHAR, row_number BIGINT, reason VARCHAR)")
    _check_layout(data_dir)
    return {name: _load_file(con, name, data_dir / f"{name}.csv", work_dir) for name in FILES}


def _check_layout(data_dir: Path) -> None:
    if not data_dir.is_dir():
        raise InputError(f"Data folder not found: {data_dir}")
    missing = [f"{name}.csv" for name in FILES if not (data_dir / f"{name}.csv").is_file()]
    if missing:
        raise InputError(f"Missing from {data_dir}: {', '.join(missing)}")


def _load_file(con, name: str, source: Path, work_dir: Path) -> int:
    columns = FILES[name]
    staged = work_dir / f"{name}_staged.csv"
    malformed, rows_read = [], 0
    with open(source, newline="", encoding="utf-8-sig", errors="replace") as src, \
            open(staged, "w", newline="", encoding="utf-8") as out:
        reader = csv.reader(src)
        header = [column.strip().upper() for column in next(reader, [])]
        absent = [column for column in columns if column.upper() not in header]
        if absent:
            raise InputError(f"{source.name} has no column: {', '.join(absent)}")
        positions = [header.index(column.upper()) for column in columns]
        writer = csv.writer(out)
        for rows_read, row in enumerate(reader, start=1):
            if len(row) != len(header):
                malformed.append((name, rows_read, "wrong_number_of_fields"))
                continue
            writer.writerow([rows_read] + [_clean_text(row[position]) for position in positions])

    column_types = {"row_number": "BIGINT", **{column: "VARCHAR" for column in columns}}
    con.execute(
        f"CREATE TABLE raw_{name} AS SELECT * FROM read_csv(?, header=false, delim=',', quote='\"', "
        f"escape='\"', nullstr='', max_line_size=20000000, auto_detect=false, columns={column_types})",
        [str(staged)],
    )
    staged.unlink()
    if malformed:
        con.executemany("INSERT INTO rejected VALUES (?, ?, ?)", malformed)
    return rows_read


def _clean_text(value: str) -> str:
    value = value.strip()
    return "" if value.lower() in BLANK_WORDS else value
