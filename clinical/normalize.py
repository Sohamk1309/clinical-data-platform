"""Step 2. Clean the raw text tables into typed clean_* tables.

Each row gets at most one rejection reason (the first rule it breaks). Rejected rows go to the
`rejected` log. Rules that repair a row instead of rejecting it are counted in `repairs`.
"""
from __future__ import annotations

from collections import Counter
from datetime import date

import duckdb

from .config import FILES, MAX_STORED_AGE, MAX_TEXT_LENGTH, RULES_DIR
from .drugs import generic_name

# Why each rule exists. Shown in the report and the web page.
REJECTION_RULES = {
    "wrong_number_of_fields": "The row has more or fewer fields than the header, so values may sit in the wrong column.",
    "missing_patient_id": "Without a patient the row cannot be used.",
    "invalid_birth_date": "Age cannot be worked out without a real birth date that is not in the future.",
    "duplicate_patient": "This patient ID already appeared. The first row is kept.",
    "unknown_patient": "The patient is not in the accepted rows of patients.csv.",
    "missing_code": "Without a code we do not know which diagnosis, drug or test it is.",
    "invalid_date": "The date is blank, impossible or in an unknown format. We never guess dates.",
    "date_in_future": "A record cannot be dated later than the day the pipeline runs.",
    "date_before_birth": "A record cannot be dated before the patient was born.",
    "missing_value": "A test without a result answers nothing.",
    "value_not_a_number": "The test is marked numeric but its value is not a number.",
    "missing_unit": "This test normally has a unit. Guessing one could change the result.",
    "unit_not_convertible": "The unit is wrong for this test and we have no safe conversion.",
    "implausible_value": "The value is outside what is physically possible for this test.",
    "repeated_row": "Every field matches an earlier row. The first copy is kept.",
}

REPAIR_RULES = {
    "timestamp_to_date": "Timestamps became calendar dates, exactly as written, with no time zone change.",
    "stop_before_start_cleared": "The stop date came before the start date. The stop is blanked, the row is kept.",
    "invalid_stop_cleared": "The stop date was impossible. The stop is blanked, the row is kept.",
    "invalid_death_date_cleared": "The death date was impossible or before birth. It is blanked, the patient is kept.",
    "generic_drug_name": "Brand, strength, salt and form were removed to leave the generic name.",
    "unit_spelling": "Two spellings of the same unit were merged, such as K/uL and 10*3/uL.",
    "unit_converted": "The result was converted, or a wrong label corrected, to the one agreed unit for the test.",
    "long_signal_withheld": "Raw ECG traces are unique to a person, like a fingerprint, so the trace is removed.",
    "blank_stop_kept": "A blank stop date means ongoing, so the row is kept.",
    "after_death_kept": "The record is dated after death, as death certificates are. It is kept and counted here.",
}


def normalize(con: duckdb.DuckDBPyConnection) -> list:
    """Create clean_* tables. Returns a list of repairs: rule, file, rows, why."""
    _create_macros(con)
    _load_rules(con)
    repairs = _Repairs(con)
    _clean_patients(con, repairs)
    _clean_conditions(con, repairs)
    _clean_medications(con, repairs)
    _clean_observations(con, repairs)
    return repairs.rows


class _Repairs:
    def __init__(self, con):
        self.con, self.rows = con, []

    def count(self, rule: str, file: str, sql: str) -> None:
        affected = self.con.execute(sql).fetchone()[0]
        if affected:
            self.rows.append({"rule": rule, "file": file, "rows": affected, "why": REPAIR_RULES[rule]})


def _create_macros(con) -> None:
    # Takes the first ten characters: the calendar date as written. Impossible dates become NULL.
    con.execute("""CREATE MACRO calendar_date(x) AS CASE
        WHEN regexp_full_match(x, '\\d{4}-\\d{2}-\\d{2}([T ]\\d{2}:\\d{2}.*)?')
        THEN try_cast(left(x, 10) AS DATE) END""")
    # Completed years: the birthday itself counts, the day before does not.
    con.execute("""CREATE MACRO age_on(birth, day) AS
        year(day) - year(birth) - CASE WHEN strftime(day, '%m%d') < strftime(birth, '%m%d') THEN 1 ELSE 0 END""")
    con.execute(f"CREATE MACRO stored_age(birth, day) AS least(age_on(birth, day), {MAX_STORED_AGE})")


def _load_rules(con) -> None:
    for name in ("lab_units", "unit_spellings", "plausible_ranges"):
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM read_csv(?, header=true, all_varchar=true)",
                    [str(RULES_DIR / f"{name}.csv")])
    con.execute("""CREATE TABLE unit_conversions AS SELECT code, from_unit, to_unit, factor::DOUBLE AS factor,
        "offset"::DOUBLE AS add_after, coalesce(min_value::DOUBLE, '-infinity'::DOUBLE) AS min_value,
        coalesce(max_value::DOUBLE, 'infinity'::DOUBLE) AS max_value
        FROM read_csv(?, header=true, all_varchar=true)""", [str(RULES_DIR / "unit_conversions.csv")])


def _split(con, file: str) -> None:
    """Move rows of checked_<file> with a reason to the log, then drop exact repeats of the rest."""
    con.execute(f"INSERT INTO rejected SELECT '{file}', row_number, reason FROM checked_{file} WHERE reason IS NOT NULL")
    every_field = ", ".join(f'"{column}"' for column in FILES[file])
    con.execute(f"""CREATE TABLE good_{file} AS SELECT * EXCLUDE (reason),
        row_number() OVER (PARTITION BY {every_field} ORDER BY row_number) AS copy_number
        FROM checked_{file} WHERE reason IS NULL""")
    con.execute(f"INSERT INTO rejected SELECT '{file}', row_number, 'repeated_row' FROM good_{file} WHERE copy_number > 1")
    con.execute(f"DELETE FROM good_{file} WHERE copy_number > 1")
    con.execute(f"DROP TABLE checked_{file}")


def _clean_patients(con, repairs: _Repairs) -> None:
    con.execute("""CREATE TABLE checked_patients AS
        WITH dated AS (
            SELECT *, calendar_date(BIRTHDATE) AS birth, calendar_date(DEATHDATE) AS death FROM raw_patients),
        checked AS (
            SELECT *, CASE
                WHEN Id IS NULL THEN 'missing_patient_id'
                WHEN birth IS NULL OR birth > ?::DATE THEN 'invalid_birth_date' END AS reason FROM dated)
        SELECT * REPLACE (CASE
            WHEN reason IS NULL AND row_number() OVER (PARTITION BY Id, reason ORDER BY row_number) > 1
            THEN 'duplicate_patient' ELSE reason END AS reason) FROM checked""", [date.today()])
    _split(con, "patients")
    bad_death = "DEATHDATE IS NOT NULL AND (death IS NULL OR death < birth)"
    repairs.count("invalid_death_date_cleared", "patients", f"SELECT count(*) FROM good_patients WHERE {bad_death}")
    con.execute(f"""CREATE TABLE clean_patients AS SELECT *,
        CASE WHEN {bad_death} THEN NULL ELSE death END AS death_date FROM good_patients""")


# Checks shared by the three files that hold dated records about a patient.
_RECORD_CHECKS = """
    WHEN r.PATIENT IS NULL THEN 'missing_patient_id'
    WHEN p.Id IS NULL THEN 'unknown_patient'
    WHEN r.CODE IS NULL THEN 'missing_code'
    WHEN r.start_day IS NULL THEN 'invalid_date'
    WHEN r.start_day > current_date THEN 'date_in_future'
    WHEN r.start_day < p.birth THEN 'date_before_birth'"""


def _check_started_records(con, file: str, repairs: _Repairs) -> None:
    con.execute(f"""CREATE TABLE checked_{file} AS
        WITH r AS (SELECT *, calendar_date(START) AS start_day, calendar_date(STOP) AS stop_day FROM raw_{file})
        SELECT r.*, p.birth, p.death_date, CASE {_RECORD_CHECKS} END AS reason
        FROM r LEFT JOIN clean_patients p ON p.Id = r.PATIENT""")
    _split(con, file)
    counts = {
        "timestamp_to_date": "length(START) > 10",
        "blank_stop_kept": "STOP IS NULL",
        "invalid_stop_cleared": "STOP IS NOT NULL AND stop_day IS NULL",
        "stop_before_start_cleared": "stop_day < start_day",
        "after_death_kept": "start_day > death_date",
    }
    for rule, condition in counts.items():
        repairs.count(rule, file, f"SELECT count(*) FROM good_{file} WHERE {condition}")


def _clean_conditions(con, repairs: _Repairs) -> None:
    _check_started_records(con, "conditions", repairs)
    con.execute("""CREATE TABLE clean_conditions AS SELECT PATIENT, ENCOUNTER, CODE AS code,
        coalesce(DESCRIPTION, 'Unnamed') AS name, start_day AS start_date,
        CASE WHEN stop_day >= start_day THEN stop_day END AS stop_date,
        stored_age(birth, start_day) AS age_at_start FROM good_conditions""")


def _clean_medications(con, repairs: _Repairs) -> None:
    _check_started_records(con, "medications", repairs)
    labels = con.execute("SELECT DISTINCT DESCRIPTION FROM good_medications WHERE DESCRIPTION IS NOT NULL").fetchall()
    con.execute("CREATE TABLE drug_names (label VARCHAR, drug VARCHAR)")
    if labels:
        con.executemany("INSERT INTO drug_names VALUES (?, ?)", [(label, generic_name(label)) for (label,) in labels])
    repairs.count("generic_drug_name", "medications",
                  "SELECT count(*) FROM good_medications m JOIN drug_names d ON d.label = m.DESCRIPTION WHERE d.drug <> d.label")
    con.execute("""CREATE TABLE clean_medications AS SELECT PATIENT, ENCOUNTER, PAYER, CODE AS code,
        coalesce(d.drug, 'unnamed') AS drug, start_day AS start_date,
        CASE WHEN stop_day >= start_day THEN stop_day END AS stop_date,
        stored_age(birth, start_day) AS age_at_start, REASONCODE AS reason_code, REASONDESCRIPTION AS reason_name
        FROM good_medications m LEFT JOIN drug_names d ON d.label = m.DESCRIPTION""")


def _agree_on_units(con) -> None:
    """Tests missing from lab_units.csv (another dataset) use the most common unit found in the folder."""
    con.execute("""CREATE TABLE agreed_units AS
        SELECT code, unit FROM lab_units
        UNION ALL
        SELECT CODE, arg_max(unit, (uses, unit)) FROM (
            SELECT o.CODE, coalesce(s.to_unit, o.UNITS) AS unit, count(*) AS uses
            FROM raw_observations o LEFT JOIN unit_spellings s ON s.from_unit = o.UNITS
            WHERE o.UNITS IS NOT NULL AND try_cast(o.VALUE AS DOUBLE) IS NOT NULL
              AND o.CODE NOT IN (SELECT code FROM lab_units) GROUP BY 1, 2)
        GROUP BY CODE""")


def _clean_observations(con, repairs: _Repairs) -> None:
    _agree_on_units(con)
    con.execute(f"""CREATE TABLE checked_observations AS
        WITH parsed AS (
            SELECT o.*, calendar_date(o.DATE) AS start_day, try_cast(o.VALUE AS DOUBLE) AS number,
                coalesce(s.to_unit, o.UNITS) AS unit, s.to_unit IS NOT NULL AS respelled,
                coalesce(lower(o.TYPE), '') <> 'text' AS is_numeric
            FROM raw_observations o LEFT JOIN unit_spellings s ON s.from_unit = o.UNITS),
        r AS (
            SELECT parsed.*, a.unit AS agreed_unit, c.factor,
                CASE WHEN parsed.unit = a.unit OR a.unit IS NULL THEN number
                     ELSE round(number * c.factor + c.add_after, 2) END AS final_number
            FROM parsed LEFT JOIN agreed_units a ON a.code = parsed.CODE
            LEFT JOIN unit_conversions c ON c.code = parsed.CODE AND c.from_unit = parsed.unit
                AND c.to_unit = a.unit AND number >= c.min_value AND number < c.max_value)
        SELECT r.*, p.birth, p.death_date, CASE {_RECORD_CHECKS}
            WHEN r.VALUE IS NULL THEN 'missing_value'
            WHEN is_numeric AND (number IS NULL OR NOT isfinite(number)) THEN 'value_not_a_number'
            WHEN is_numeric AND r.unit IS NULL AND agreed_unit IS NOT NULL THEN 'missing_unit'
            WHEN is_numeric AND final_number IS NULL THEN 'unit_not_convertible'
            WHEN is_numeric AND (final_number < g.min_value::DOUBLE OR final_number > g.max_value::DOUBLE)
                THEN 'implausible_value' END AS reason
        FROM r LEFT JOIN clean_patients p ON p.Id = r.PATIENT
        LEFT JOIN plausible_ranges g ON g.code = r.CODE""")
    _split(con, "observations")
    long_text = f"NOT is_numeric AND length(VALUE) > {MAX_TEXT_LENGTH}"
    counts = {
        "timestamp_to_date": "length(DATE) > 10",
        "unit_spelling": "is_numeric AND respelled",
        "unit_converted": "is_numeric AND unit <> agreed_unit",
        "long_signal_withheld": long_text,
        "after_death_kept": "start_day > death_date",
    }
    for rule, condition in counts.items():
        repairs.count(rule, "observations", f"SELECT count(*) FROM good_observations WHERE {condition}")
    con.execute(f"""CREATE TABLE clean_observations AS SELECT PATIENT, ENCOUNTER, CODE AS code,
        coalesce(DESCRIPTION, 'Unnamed') AS name, start_day AS date,
        CASE WHEN is_numeric THEN final_number END AS value_number,
        CASE WHEN is_numeric THEN NULL WHEN {long_text} THEN '[signal withheld]' ELSE VALUE END AS value_text,
        CASE WHEN is_numeric THEN coalesce(agreed_unit, unit) END AS unit,
        stored_age(birth, start_day) AS age FROM good_observations""")


# What a blank means, for fields where the row can still be used. Blanks elsewhere reject the row.
_BLANK_MEANING = {
    "DEATHDATE": "Patient has no recorded death",
    "STOP": "Still ongoing",
    "UNITS": "Text results such as smoking status have no unit. Numeric results without one are removed",
    "ENCOUNTER": "Not linked to a visit",
    "REASONCODE": "No reason was recorded",
    "REASONDESCRIPTION": "No reason was recorded",
    "DRIVERS": "No made-up ID is created", "PASSPORT": "No made-up ID is created", "SSN": "No made-up ID is created",
}
_BLANK_REJECTS = {"Id", "BIRTHDATE", "PATIENT", "START", "DATE", "CODE", "VALUE"}


def blank_fields(con) -> list:
    """Rows with a blank in each field of the raw files, and what we did about it."""
    found = []
    for file, columns in FILES.items():
        counts = con.execute(f"SELECT {', '.join(f'count(*) - count({column})' for column in columns)} FROM raw_{file}").fetchone()
        for column, blanks in zip(columns, counts):
            if blanks:
                removes = column in _BLANK_REJECTS
                meaning = "Row removed" if removes else _BLANK_MEANING.get(column, "Field is not copied to the private dataset")
                found.append({"file": file, "field": column, "rows": blanks, "treatment": meaning})
    return found


def rejection_summary(con) -> list:
    rows = con.execute("SELECT reason, file, count(*) FROM rejected GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2").fetchall()
    return [{"rule": reason, "file": file, "rows": count, "why": REJECTION_RULES[reason]} for reason, file, count in rows]


def rejected_per_file(con) -> Counter:
    return Counter(dict(con.execute("SELECT file, count(*) FROM rejected GROUP BY 1").fetchall()))
