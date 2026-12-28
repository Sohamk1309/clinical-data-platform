"""Step 3. Replace every identifier with a stable made-up ID and shift each patient's dates.

IDs come from HMAC-SHA256 with a secret key: the same input and key always give the same ID, but
without the key nobody can reverse an ID or test a guess. A plain hash would let anyone who knows
a patient's number hash it and find them.
"""
from __future__ import annotations

import csv
import hashlib
import hmac
import os
import secrets
from pathlib import Path

from .config import KEY_ENV_VAR, KEY_FILE, MAX_SHIFT_DAYS

MIN_KEY_LENGTH = 32


def load_key() -> bytes:
    """Use the environment variable if set, otherwise a private key file made on the first run."""
    text = os.environ.get(KEY_ENV_VAR, "")
    if not text and KEY_FILE.exists():
        text = KEY_FILE.read_text().strip()
    if not text:
        text = secrets.token_hex(32)
        KEY_FILE.write_text(text)
        KEY_FILE.chmod(0o600)
    if len(text) < MIN_KEY_LENGTH:
        raise ValueError(f"The secret key must have at least {MIN_KEY_LENGTH} characters.")
    return text.encode()


class Pseudonymizer:
    def __init__(self, key: bytes):
        self._key = key

    def _digest(self, kind: str, value: str) -> bytes:
        return hmac.digest(self._key, f"{kind}:{value}".encode(), hashlib.sha256)

    def made_up_id(self, kind: str, value: str) -> str:
        """`kind` separates namespaces, so an SSN and a passport with the same digits never match."""
        return f"{kind}-{self._digest(kind, value).hex()[:20]}"

    def shift_days(self, patient: str) -> int:
        """A fixed non-zero shift for this patient, from -MAX_SHIFT_DAYS to +MAX_SHIFT_DAYS."""
        number = int.from_bytes(self._digest("shift", patient)[:8], "big") % (2 * MAX_SHIFT_DAYS)
        days = number - MAX_SHIFT_DAYS
        return days if days < 0 else days + 1


def write_private_tables(con, key: bytes, work_dir: Path, shift_dates: bool) -> None:
    """Fill the attached database `private` with tables that hold no original identifier."""
    ids = Pseudonymizer(key)
    _map_patients(con, ids, work_dir, shift_dates)
    _map_ids(con, ids, work_dir, "encounter_map", "ENC", "ENCOUNTER", ("conditions", "medications", "observations"))
    _map_ids(con, ids, work_dir, "payer_map", "PAY", "PAYER", ("medications",))

    # Not copied at all: birth date, birthplace, city, county, ZIP, coordinates, marital status, costs.
    # Ages were already worked out from the real dates, so no birth date is needed.
    con.execute("""CREATE TABLE private.patients AS
        SELECT m.* EXCLUDE (original, shift), p.GENDER AS sex, p.RACE AS race, p.ETHNICITY AS ethnicity,
            p.death_date IS NOT NULL AS deceased, p.death_date + m.shift AS death_date
        FROM clean_patients p JOIN patient_map m ON m.original = p.Id ORDER BY m.patient_id""")
    con.execute("""CREATE TABLE private.conditions AS
        SELECT m.patient_id, e.made_up AS encounter_id, code, name,
            start_date + m.shift AS start_date, stop_date + m.shift AS stop_date, age_at_start
        FROM clean_conditions c JOIN patient_map m ON m.original = c.PATIENT
        LEFT JOIN encounter_map e ON e.original = c.ENCOUNTER ORDER BY 1, 5, 3""")
    con.execute("""CREATE TABLE private.medications AS
        SELECT m.patient_id, e.made_up AS encounter_id, y.made_up AS payer_id, code, drug,
            start_date + m.shift AS start_date, stop_date + m.shift AS stop_date, age_at_start, reason_code, reason_name
        FROM clean_medications c JOIN patient_map m ON m.original = c.PATIENT
        LEFT JOIN encounter_map e ON e.original = c.ENCOUNTER
        LEFT JOIN payer_map y ON y.original = c.PAYER ORDER BY 1, 6, 4""")
    con.execute("""CREATE TABLE private.observations AS
        SELECT m.patient_id, e.made_up AS encounter_id, code, name, date + m.shift AS date,
            value_number, value_text, unit, age
        FROM clean_observations c JOIN patient_map m ON m.original = c.PATIENT
        LEFT JOIN encounter_map e ON e.original = c.ENCOUNTER ORDER BY 1, 5, 3""")


def _map_patients(con, ids: Pseudonymizer, work_dir: Path, shift_dates: bool) -> None:
    people = con.execute("""SELECT Id, concat_ws(' ', PREFIX, FIRST, LAST, SUFFIX, MAIDEN),
        concat_ws(', ', ADDRESS, CITY, COUNTY, STATE, ZIP), SSN, DRIVERS, PASSPORT FROM clean_patients""").fetchall()
    kinds = ("NAME", "ADDR", "SSN", "LIC", "PASS")
    rows = []
    for patient, *details in people:
        made_up = [ids.made_up_id(kind, value) if value else "" for kind, value in zip(kinds, details)]
        rows.append([patient, ids.shift_days(patient) if shift_dates else 0, ids.made_up_id("PAT", patient), *made_up])
    columns = {"original": "VARCHAR", "shift": "INTEGER", "patient_id": "VARCHAR", "name_id": "VARCHAR",
               "address_id": "VARCHAR", "ssn_id": "VARCHAR", "licence_id": "VARCHAR", "passport_id": "VARCHAR"}
    _bulk_load(con, work_dir, "patient_map", columns, rows)


def _map_ids(con, ids: Pseudonymizer, work_dir: Path, table: str, kind: str, column: str, files: tuple) -> None:
    union = " UNION ".join(f"SELECT DISTINCT {column} FROM clean_{file} WHERE {column} IS NOT NULL" for file in files)
    rows = [(value, ids.made_up_id(kind, value)) for (value,) in con.execute(union).fetchall()]
    _bulk_load(con, work_dir, table, {"original": "VARCHAR", "made_up": "VARCHAR"}, rows)


def _bulk_load(con, work_dir: Path, table: str, columns: dict, rows: list) -> None:
    """Load through a temporary CSV, which is far faster than inserting row by row."""
    path = work_dir / f"{table}.csv"
    with open(path, "w", newline="", encoding="utf-8") as handle:
        csv.writer(handle).writerows(rows)
    con.execute(f"CREATE TABLE {table} AS SELECT * FROM read_csv(?, header=false, delim=',', quote='\"', "
                f"escape='\"', nullstr='', auto_detect=false, columns={columns})", [str(path)])
    path.unlink()
