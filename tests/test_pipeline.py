import csv

import duckdb
import pytest

from clinical.bad_inputs import run_bad_input_tests
from clinical.config import DATABASE_NAME, REJECTED_NAME
from clinical.drugs import generic_name
from clinical.ingest import InputError
from clinical.pipeline import run


def query(output, sql):
    with duckdb.connect(str(output / DATABASE_NAME), read_only=True) as con:
        return con.execute(sql).fetchall()


@pytest.mark.parametrize("result", run_bad_input_tests(), ids=lambda result: result["title"])
def test_bad_input(result):
    assert result["passed"], result["actual"]


def test_every_row_is_accounted_for(process, data):
    data.hba1c("person-0")
    data.drug("nobody")
    report, _, output = process(data)
    with open(output / REJECTED_NAME, newline="") as handle:
        assert len(list(csv.DictReader(handle))) == 2
    assert all(row["read"] == row["kept"] + row["removed"] for row in report["files"])


def test_row_with_missing_fields_is_logged_not_fatal(tmp_path, data):
    folder = data.write(tmp_path / "data")
    with open(folder / "conditions.csv", "a") as handle:
        handle.write("2010-01-01,person-0\n")
    report = run(folder, tmp_path / "out", key=b"k" * 32, log=lambda message: None)
    assert [(row["rule"], row["rows"]) for row in report["rejections"]] == [("wrong_number_of_fields", 1)]


def test_missing_file_gives_a_clear_message(tmp_path, data):
    folder = data.write(tmp_path / "data")
    (folder / "observations.csv").unlink()
    with pytest.raises(InputError, match="observations.csv"):
        run(folder, tmp_path / "out", key=b"k" * 32, log=lambda message: None)


def test_impossible_stop_date_is_blanked_and_row_kept(process, data):
    data.drug("person-0", start="2015-01-10T00:00:00Z", stop="2015-01-01T00:00:00Z", label="Aspirin 81 MG Oral Tablet")
    _, _, output = process(data)
    assert query(output, "SELECT stop_date FROM medications WHERE drug = 'aspirin'") == [(None,)]


def test_mislabelled_globulin_is_relabelled_not_divided(process, data):
    for value in ("2.7", "27"):
        data.add("observations", DATE="2011-01-01T00:00:00Z", PATIENT="person-0", CODE="10834-0",
                 DESCRIPTION="Globulin", VALUE=value, UNITS="g/L", TYPE="numeric")
    _, _, output = process(data)
    assert query(output, "SELECT value_number, unit FROM observations WHERE code = '10834-0'") == [(2.7, "g/dL")] * 2


@pytest.mark.parametrize("label, expected", [
    ("24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet", "metformin"),
    ("Amoxicillin 250 MG / Clavulanate 125 MG Oral Tablet", "amoxicillin / clavulanate"),
    ("Sodium Chloride 9 MG/ML Injectable Solution", "sodium chloride"),
    ("Yaz 28 Day Pack", "drospirenone / ethinyl estradiol"),
])
def test_generic_drug_name(label, expected):
    assert generic_name(label) == expected
