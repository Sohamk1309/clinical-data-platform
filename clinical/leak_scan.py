"""Our own feature: search every output for the original identifiers before anything is published.

The scanner does not trust the privacy step. It takes the real names, addresses and ID numbers from
the raw files and looks for them in the finished database and in every report file. One match stops
the run and nothing is published.
"""
from __future__ import annotations

import re
from pathlib import Path

ORIGINAL_ID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.IGNORECASE)
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
MADE_UP_ID = re.compile(r"(PAT|NAME|ADDR|SSN|LIC|PASS|ENC|PAY)-[0-9a-f]{20}")
TOKEN = re.compile(r"[^\s,;:\"'(){}\[\]]+")

# The only columns allowed in the private dataset. Adding one is a deliberate privacy decision, so a
# new column such as birth_date or zip stops the run until someone approves it here.
APPROVED_COLUMNS = {
    "patients": {"patient_id", "name_id", "address_id", "ssn_id", "licence_id", "passport_id", "sex", "race",
                 "ethnicity", "deceased", "death_date"},
    "conditions": {"patient_id", "encounter_id", "code", "name", "start_date", "stop_date", "age_at_start"},
    "medications": {"patient_id", "encounter_id", "payer_id", "code", "drug", "start_date", "stop_date",
                    "age_at_start", "reason_code", "reason_name"},
    "observations": {"patient_id", "encounter_id", "code", "name", "date", "value_number", "value_text", "unit", "age"},
}


class PrivacyLeak(Exception):
    """An original identifier was found in an output. The message never repeats the identifier."""


def scan_outputs(con, files: list) -> dict:
    """Raise PrivacyLeak on any match, otherwise return what was checked."""
    single_words, phrases = _original_identifiers(con)
    texts_checked, leaks = 0, []

    def check(place: str, text: str) -> None:
        tokens = set(TOKEN.findall(text.lower()))
        if (ORIGINAL_ID.search(text) or SSN.search(text) or tokens & single_words
                or any(phrase in text.lower() for phrase in phrases)):
            leaks.append(place)

    all_columns = con.execute("""SELECT table_name, column_name FROM duckdb_columns()
        WHERE database_name = 'private'""").fetchall()
    leaks += [f"{table}.{column} (column not approved)" for table, column in all_columns
              if column not in APPROVED_COLUMNS.get(table, set())]
    columns = con.execute("""SELECT table_name, column_name FROM duckdb_columns()
        WHERE database_name = 'private' AND data_type = 'VARCHAR' ORDER BY 1, 2""").fetchall()
    for table, column in columns:
        place = f"{table}.{column}"
        is_id_column = column.endswith("_id")
        values = con.execute(f'SELECT DISTINCT "{column}" FROM private.{table} WHERE "{column}" IS NOT NULL').fetchall()
        texts_checked += len(values)
        if is_id_column:
            if any(not MADE_UP_ID.fullmatch(value) for (value,) in values):
                leaks.append(place)
        else:
            check(place, "\n".join(value for (value,) in values))
    for path in files:
        texts_checked += 1
        check(path.name, Path(path).read_text(encoding="utf-8"))
    if leaks:
        raise PrivacyLeak(f"Original identifiers found in: {', '.join(sorted(set(leaks)))}. Nothing was published.")
    return {"passed": True, "identifiers_searched": len(single_words) + len(phrases),
            "values_checked": texts_checked, "columns_checked": len(all_columns), "files_checked": len(files)}


def _original_identifiers(con) -> tuple:
    """ID numbers and unusual names are matched as whole words, addresses and full names as phrases.

    A plain surname such as "Long" is only matched as part of the full name, because it is also an
    ordinary word in drug and diagnosis names.
    """
    words, phrases = set(), set()
    rows = con.execute("SELECT Id, SSN, DRIVERS, PASSPORT, LAT, LON, BIRTHDATE, FIRST, LAST, MAIDEN, ADDRESS FROM raw_patients").fetchall()
    for *numbers, first, last, maiden, address in rows:
        # Very short values would match ordinary numbers by accident.
        words.update(value.lower() for value in numbers if value and len(value) >= 6)
        words.update(name.lower() for name in (first, last, maiden) if name and re.search(r"[A-Za-z]\d", name))
        if first and last:
            phrases.add(f"{first} {last}".lower())
        if address and len(address) >= 6:
            phrases.add(address.lower())
    return words, phrases
