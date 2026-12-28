import duckdb
import pytest
from fastapi.testclient import TestClient

from clinical import privacy
from clinical.api import create_app
from clinical.config import DATABASE_NAME
from clinical.leak_scan import PrivacyLeak, scan_outputs
from clinical.overlap import OverlapGuard
from clinical.queries import RESEARCH_QUESTION, CountRequest, PatientCounter, _safe_steps


def query(output, sql):
    with duckdb.connect(str(output / DATABASE_NAME), read_only=True) as con:
        return con.execute(sql).fetchall()


def test_made_up_ids_are_stable_and_depend_on_the_key(process, data):
    ids = [query(process(data, name, **options)[2], "SELECT patient_id, name_id FROM patients")
           for name, options in (("one", {}), ("two", {}), ("other", {"key": b"z" * 32}))]
    assert ids[0] == ids[1]
    assert not set(ids[0]) & set(ids[2])


def test_date_shift_moves_dates_but_not_the_answer_or_the_gaps(process, data):
    _, plain, plain_output = process(data, "plain", shift_dates=False)
    _, shifted, shifted_output = process(data, "shifted")
    dates = "SELECT min(start_date) FROM medications GROUP BY patient_id ORDER BY patient_id"
    gaps = """SELECT o.date - m.start_date FROM observations o JOIN medications m USING (patient_id) ORDER BY patient_id"""
    assert all(a != b for a, b in zip(query(plain_output, dates), query(shifted_output, dates)))
    assert query(plain_output, gaps) == query(shifted_output, gaps)
    assert plain.count(RESEARCH_QUESTION) == shifted.count(RESEARCH_QUESTION)


@pytest.mark.parametrize("leak", ["person-3 Example Street", "Testname1 Sampleperson-3", "999-00-0003"])
def test_leak_stops_the_run_and_publishes_nothing(tmp_path, process, data, leak):
    data.add("conditions", START="2012-01-01", PATIENT="person-3", CODE="1", DESCRIPTION=f"Letter sent to {leak}")
    with pytest.raises(PrivacyLeak) as error:
        process(data)
    assert leak not in str(error.value)
    assert list((tmp_path / "output").iterdir()) == []


def test_raw_ecg_trace_is_withheld(process, data):
    data.add("observations", DATE="2011-01-01T00:00:00Z", PATIENT="person-0", CODE="29303009",
             DESCRIPTION="ECG", VALUE="0.01 " * 100, TYPE="text")
    _, _, output = process(data)
    assert query(output, "SELECT value_text FROM observations WHERE code = '29303009'") == [("[signal withheld]",)]


def test_oldest_ages_are_grouped(process, data):
    data.patient("old", birth="1905-01-01")
    data.diabetes("old")
    _, _, output = process(data)
    assert query(output, "SELECT max(age_at_start) FROM conditions") == [(90,)]


def test_short_key_is_rejected(monkeypatch):
    monkeypatch.setenv("CLINICAL_SECRET_KEY", "short")
    with pytest.raises(ValueError):
        privacy.load_key()


def test_small_drop_between_steps_is_hidden():
    steps = [(label, frozenset(range(size))) for label, size in (("a", 100), ("b", 78), ("c", 76))]
    assert [group and len(group) for _, group in _safe_steps(steps)] == [100, None, 76]


@pytest.mark.parametrize("size, allowed", [(76, True), (77, False), (85, False), (86, True), (67, False), (66, True)])
def test_overlap_guard_refuses_differences_of_1_to_9(size, allowed):
    guard = OverlapGuard()
    guard.remember(frozenset(range(76)))
    assert guard.allows(frozenset(range(size))) is allowed


def test_overlap_guard_compares_people_not_sizes():
    guard = OverlapGuard()
    guard.remember(frozenset(range(50)))
    assert not guard.allows(frozenset(range(1, 51)))  # same size, one person swapped


def test_repeating_a_question_is_fine_but_a_near_copy_is_refused(process, data):
    data.patient("extra", GENDER="M")
    data.diabetes("extra")
    _, _, output = process(data)
    counter = PatientCounter(output / DATABASE_NAME, OverlapGuard())
    everyone = CountRequest(diagnoses=["44054006"])
    assert counter.count(everyone)["count"] == counter.count(everyone)["count"] == 11
    assert counter.count(CountRequest(diagnoses=["44054006"], sex="F"))["reason"] == "too_close"
    counter.close()


def test_unapproved_column_is_a_leak():
    with duckdb.connect() as con:
        con.execute("ATTACH ':memory:' AS private")
        con.execute("CREATE TABLE private.patients (patient_id VARCHAR, birth_date DATE)")
        con.execute("""CREATE TABLE raw_patients (Id VARCHAR, SSN VARCHAR, DRIVERS VARCHAR, PASSPORT VARCHAR, LAT VARCHAR,
            LON VARCHAR, BIRTHDATE VARCHAR, "FIRST" VARCHAR, "LAST" VARCHAR, MAIDEN VARCHAR, ADDRESS VARCHAR)""")
        with pytest.raises(PrivacyLeak, match="patients.birth_date"):
            scan_outputs(con, [])


def test_api_answers_refuses_and_rejects(process, data):
    data.drug("person-0", label="Raredrug 5 MG Oral Tablet")
    client = TestClient(create_app(process(data)[2]))
    assert client.get("/api/research-question").json()["count"] == 10
    refused = client.post("/api/count", json={"drugs": ["raredrug"]}).json()
    assert (refused["status"], refused["count"], refused["steps"]) == ("refused", None, [])
    assert "raredrug" not in client.get("/api/catalog").text
    assert client.post("/api/count", json={"patient_id": "person-0"}).status_code == 422
    assert client.post("/api/count", json={"min_age": 18}).status_code == 422
    assert client.get("/").status_code == 200
