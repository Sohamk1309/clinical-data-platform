"""Run every step in order and publish the results only if the leak scan passes."""
from __future__ import annotations

import csv
import json
import os
import shutil
import tempfile
import time
from pathlib import Path

import duckdb

from . import ingest, leak_scan, normalize, privacy
from .config import DATABASE_NAME, FILES, MIN_COUNT, REJECTED_NAME, REPORT_NAME
from .queries import RESEARCH_QUESTION, RESEARCH_QUESTION_TEXT, PatientCounter


def run(data_dir: Path, output_dir: Path, shift_dates: bool = True, key: bytes = None, log=print) -> dict:
    started = time.time()
    key = key or privacy.load_key()
    output_dir.mkdir(parents=True, exist_ok=True)
    # Raw data only ever lives in this temporary folder, which is deleted even if the run fails.
    work_dir = Path(tempfile.mkdtemp(prefix=".working-", dir=output_dir))
    try:
        con = duckdb.connect(str(work_dir / "staging.duckdb"))
        log("1/5  Loading the four files")
        rows_read = ingest.load_folder(con, Path(data_dir), work_dir)
        log("2/5  Cleaning dates, drug names, units and repeats")
        repairs = normalize.normalize(con)
        log("3/5  Replacing identifiers" + (" and shifting dates" if shift_dates else ""))
        database = work_dir / DATABASE_NAME
        con.execute(f"ATTACH '{_quoted(database)}' AS private")
        privacy.write_private_tables(con, key, work_dir, shift_dates)

        log("4/5  Checking totals and the research question")
        files = _reconcile(con, rows_read)
        answer_before = _research_count_on_real_dates(con)
        con.execute("CHECKPOINT private")
        con.execute("DETACH private")
        counter = PatientCounter(database)
        answer = counter.count(RESEARCH_QUESTION)
        counter.close()
        con.execute(f"ATTACH '{_quoted(database)}' AS private (READ_ONLY)")
        same = answer["count"] == (answer_before if answer_before >= MIN_COUNT else None)
        if not same:
            raise RuntimeError("The answer changed after the privacy step, so nothing was published.")

        report = {
            "files": files,
            "rejections": normalize.rejection_summary(con),
            "repairs": repairs,
            "blank_fields": normalize.blank_fields(con),
            "research_question": {"text": RESEARCH_QUESTION_TEXT, **answer},
            "date_shift": {"enabled": shift_dates, "answer_unchanged": same},
        }
        _write_rejected(con, work_dir / REJECTED_NAME)
        _write_json(work_dir / REPORT_NAME, report)

        log("5/5  Scanning every output for original identifiers")
        report["leak_scan"] = leak_scan.scan_outputs(con, [work_dir / REPORT_NAME, work_dir / REJECTED_NAME])
        report["seconds"] = round(time.time() - started, 1)
        _write_json(work_dir / REPORT_NAME, report)
        con.close()
        for name in (DATABASE_NAME, REJECTED_NAME, REPORT_NAME):
            os.replace(work_dir / name, output_dir / name)
        return report
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _quoted(path: Path) -> str:
    return str(path).replace("'", "''")


def _reconcile(con, rows_read: dict) -> list:
    """Rows in must equal rows kept plus rows removed, for every file."""
    removed = normalize.rejected_per_file(con)
    summary = []
    for name in FILES:
        kept = con.execute(f"SELECT count(*) FROM private.{name}").fetchone()[0]
        if rows_read[name] != kept + removed[name]:
            raise RuntimeError(f"{name}: {rows_read[name]} rows read but {kept} kept and {removed[name]} removed.")
        summary.append({"file": name, "read": rows_read[name], "kept": kept, "removed": removed[name]})
    return summary


def _research_count_on_real_dates(con) -> int:
    """The same question on the cleaned data before IDs and dates change, to prove privacy kept the answer."""
    return con.execute("""
        WITH first_metformin AS (
            SELECT PATIENT, min(start_date) AS day FROM clean_medications WHERE drug LIKE '%metformin%' GROUP BY 1)
        SELECT count(DISTINCT f.PATIENT) FROM first_metformin f
        JOIN clean_patients p ON p.Id = f.PATIENT AND age_on(p.birth, f.day) >= 18
        JOIN clean_conditions c ON c.PATIENT = f.PATIENT AND c.code = '44054006'
        JOIN clean_observations o ON o.PATIENT = f.PATIENT AND o.code = '4548-4'
            AND o.value_number > 5.7 AND o.date > f.day""").fetchone()[0]


def _write_rejected(con, path: Path) -> None:
    # Only the position and reason. Copying the bad row itself would leak what we just removed.
    rows = con.execute("SELECT file, row_number, reason FROM rejected ORDER BY 1, 2").fetchall()
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["file", "data_row_number", "reason"])
        writer.writerows((f"{file}.csv", number, reason) for file, number, reason in rows)


def _write_json(path: Path, content: dict) -> None:
    path.write_text(json.dumps(content, indent=2), encoding="utf-8")
