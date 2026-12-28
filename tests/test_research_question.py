"""Edge cases of the research question. Each extra patient should or should not change the count of 10."""
import pytest

from clinical.queries import RESEARCH_QUESTION


def answer(process, data):
    _, counter, _ = process(data)
    return counter.count(RESEARCH_QUESTION)["count"]


def add_patient(data, birth="1960-05-01", diabetic=True, start="2010-02-01T08:00:00Z", tests=()):
    data.patient("extra", birth=birth)
    if diabetic:
        data.diabetes("extra")
    data.drug("extra", start)
    for value, day in tests:
        data.hba1c("extra", value, day)


@pytest.mark.parametrize("case, options, expected", [
    ("later day counts", dict(tests=[("5.8", "2010-02-02T00:00:00Z")]), 11),
    ("same day, later hour does not", dict(tests=[("9.0", "2010-02-01T23:00:00Z")]), 10),
    ("exactly 5.7 does not", dict(tests=[("5.7", "2011-01-01T00:00:00Z")]), 10),
    ("test before metformin does not", dict(tests=[("9.0", "2009-01-01T00:00:00Z")]), 10),
    ("no diabetes does not", dict(diabetic=False, tests=[("9.0", "2011-01-01T00:00:00Z")]), 10),
    ("18th birthday counts", dict(birth="1992-02-01", tests=[("9.0", "2011-01-01T00:00:00Z")]), 11),
    ("day before 18th birthday does not", dict(birth="1992-02-02", tests=[("9.0", "2011-01-01T00:00:00Z")]), 10),
    ("many tests count one patient", dict(tests=[("9.0", "2011-01-01T00:00:00Z"), ("8.0", "2012-01-01T00:00:00Z")]), 11),
])
def test_edge_case(process, data, case, options, expected):
    add_patient(data, **options)
    assert answer(process, data) == expected, case


def test_first_metformin_row_is_the_earliest_not_the_first_in_the_file(process, data):
    add_patient(data, start="2012-01-01T00:00:00Z", tests=[("9.0", "2011-01-01T00:00:00Z")])
    data.drug("extra", "2010-01-01T00:00:00Z")
    assert answer(process, data) == 11


def test_combination_pill_counts_as_metformin(process, data):
    data.patient("extra")
    data.diabetes("extra")
    data.drug("extra", label="Metformin hydrochloride 500 MG / sitagliptin 50 MG Oral Tablet")
    data.hba1c("extra")
    assert answer(process, data) == 11


def test_diagnosis_after_metformin_still_counts(process, data):
    data.patient("extra")
    data.diabetes("extra", "2019-01-01")
    data.drug("extra")
    data.hba1c("extra")
    assert answer(process, data) == 11
