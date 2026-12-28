"""Break our own pipeline: feed it bad rows and prying queries, and show what it does with each.

Builds a tiny made-up dataset (12 invented patients), adds the bad rows, runs the real pipeline on
it and compares what happened with what we expected. Used by the tests, run.py and the web page.
"""
from __future__ import annotations

import csv
import tempfile
from pathlib import Path

import duckdb
from pydantic import ValidationError

from .config import DATABASE_NAME, FILES, MIN_COUNT, REJECTED_NAME
from .overlap import OverlapGuard
from .pipeline import run
from .queries import RESEARCH_QUESTION, CountRequest, PatientCounter

TEST_KEY = b"key-used-only-for-made-up-test-patients"
METFORMIN = "24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet"
HBA1C = ("4548-4", "Hemoglobin A1c/Hemoglobin.total in Blood")


class SampleData:
    """Rows for the four files. Fields that are not given stay blank."""

    def __init__(self):
        self.rows = {name: [] for name in FILES}

    def add(self, file: str, **fields) -> int:
        """Add one row and return its row number."""
        self.rows[file].append([fields.get(column, "") for column in FILES[file]])
        return len(self.rows[file])

    def patient(self, patient: str, birth: str = "1960-05-01", **fields) -> int:
        values = {"SSN": f"999-00-{len(self.rows['patients']):04d}", "FIRST": "Testname1", "LAST": f"Sample{patient}",
                  "ADDRESS": f"{patient} Example Street", "RACE": "white", "ETHNICITY": "nonhispanic", "GENDER": "F"}
        return self.add("patients", Id=patient, BIRTHDATE=birth, **{**values, **fields})

    def diabetes(self, patient: str, start: str = "2010-01-01") -> int:
        return self.add("conditions", START=start, PATIENT=patient, CODE="44054006", DESCRIPTION="Diabetes")

    def drug(self, patient: str, start: str = "2010-02-01T08:00:00Z", label: str = METFORMIN, code: str = "860975", stop: str = "") -> int:
        return self.add("medications", START=start, STOP=stop, PATIENT=patient, CODE=code, DESCRIPTION=label)

    def hba1c(self, patient: str, value: str = "7.0", day: str = "2011-02-01T08:00:00Z", unit: str = "%") -> int:
        return self.add("observations", DATE=day, PATIENT=patient, CODE=HBA1C[0], DESCRIPTION=HBA1C[1],
                        VALUE=value, UNITS=unit, TYPE="numeric")

    def matching_patient(self, patient: str) -> None:
        """Someone who satisfies the research question."""
        self.patient(patient)
        self.diabetes(patient)
        self.drug(patient)
        self.hba1c(patient)

    def write(self, folder: Path) -> Path:
        folder.mkdir(parents=True, exist_ok=True)
        for name, columns in FILES.items():
            with open(folder / f"{name}.csv", "w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(columns)
                writer.writerows(self.rows[name])
        return folder


def run_bad_input_tests() -> list:
    data = SampleData()
    for number in range(12):
        data.matching_patient(f"test-patient-{number:02d}")
    someone = "test-patient-00"

    bad_rows = [  # title, what we put in, file, row number, reason we expect
        ("Lab result in a unit that makes no sense", "HbA1c of 140 mg/dL", "observations",
         data.hba1c(someone, "140", unit="mg/dL"), "unit_not_convertible"),
        ("Right-looking unit, impossible value", "HbA1c of 75 labelled %", "observations",
         data.hba1c(someone, "75"), "implausible_value"),
        ("Impossible date", "HbA1c test dated 30 February 2012", "observations",
         data.hba1c(someone, day="2012-02-30T09:00:00Z"), "invalid_date"),
        ("Record for an unknown patient", "Metformin for a patient who is not in patients.csv", "medications",
         data.drug("nobody-by-this-id"), "unknown_patient"),
        ("Record from before birth", "Diabetes diagnosed in 1950, patient born in 1960", "conditions",
         data.diabetes(someone, "1950-01-01"), "date_before_birth"),
        ("Words where a number belongs", "HbA1c value of \"high\"", "observations",
         data.hba1c(someone, "high"), "value_not_a_number"),
        ("Same row twice", "An exact copy of an earlier HbA1c row", "observations",
         data.hba1c(someone), "repeated_row"),
    ]
    data.patient("test-patient-mmol", FIRST="Testname2")
    data.hba1c("test-patient-mmol", "75", unit="mmol/mol")
    data.drug(someone, label="Raredrug 5 MG Oral Tablet", code="1")

    with tempfile.TemporaryDirectory() as temporary:
        folder = data.write(Path(temporary) / "data")
        output = Path(temporary) / "output"
        run(folder, output, key=TEST_KEY, log=lambda message: None)
        with open(output / REJECTED_NAME, newline="", encoding="utf-8") as handle:
            reasons = {(row["file"], int(row["data_row_number"])): row["reason"] for row in csv.DictReader(handle)}
        with duckdb.connect(str(output / DATABASE_NAME), read_only=True) as con:
            converted = con.execute("SELECT value_number, unit FROM observations WHERE value_number NOT IN (7.0)").fetchall()
        counter = PatientCounter(output / DATABASE_NAME, OverlapGuard())
        try:
            query_results = _prying_queries(counter)
        finally:
            counter.close()

    results = []
    for title, given, file, row_number, expected in bad_rows:
        actual = reasons.get((f"{file}.csv", row_number))
        results.append(_result(title, given, actual == expected,
                               f"Row removed and logged as {actual}" if actual else "Row was accepted", "row"))
    results.insert(1, _result("Lab result in a different but known unit", "HbA1c of 75 mmol/mol", converted == [(9.01, "%")],
                              f"Converted to {converted[0][0]}{converted[0][1]} and kept" if converted else "Not converted", "row"))
    return results + query_results


def _prying_queries(counter: PatientCounter) -> list:
    rare = counter.count(CountRequest.model_validate({"drugs": ["raredrug"]}))
    nobody = counter.count(CountRequest.model_validate({"drugs": ["not a real drug"]}))
    try:
        CountRequest.model_validate({"patient_id": "test-patient-00"})
        by_id = "The query was accepted"
    except ValidationError:
        by_id = "Refused: patient_id is not something you can ask about"
    normal = counter.count(RESEARCH_QUESTION)
    # 12 patients have diabetes. 13 have an HbA1c result, so comparing the two counts would expose one person.
    close = counter.count(CountRequest.model_validate({"labs": [{"code": HBA1C[0], "comparison": "above", "value": 5.7}]}))
    return [
        _result("Query built to find one person", "Count patients on a drug only one person takes",
                rare["status"] == "refused" and rare["count"] is None, f"Refused: {rare['message']}", "query"),
        _result("Fishing for whether anyone matches", "Count patients on a drug nobody takes", nobody == rare,
                "Refused with the same message, so zero and one look alike", "query"),
        _result("Query by patient ID", "Count where patient_id is test-patient-00", by_id.startswith("Refused"), by_id, "query"),
        _result("Two safe counts that expose one person together", "Ask about 12 patients, then about 13 that include them",
                normal["status"] == "ok" and close["reason"] == "too_close",
                "First answered, second refused as too close to the first" if close["reason"] == "too_close" else "Both were answered", "query"),
        _result("Good data still works", "The research question on the 12 invented patients",
                normal["count"] == 12 >= MIN_COUNT, f"Answered {normal['count']}, so the bad rows changed nothing", "query"),
    ]


def _result(title: str, given: str, passed: bool, actual: str, kind: str) -> dict:
    return {"title": title, "input": given, "passed": passed, "actual": actual, "kind": kind}
