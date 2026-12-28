"""Second opinion on the research question, straight from the raw files.

Uses only the Python standard library and none of the pipeline's code, so the two answers can only
agree if both are right (or both misread the question in the same way).
Usage: python scripts/verify_answer.py <data folder>
"""
import csv
import sys
from pathlib import Path


def read(folder, name):
    with open(Path(folder) / name, newline="", encoding="utf-8") as handle:
        yield from csv.DictReader(handle)


def main(folder):
    births = {row["Id"]: row["BIRTHDATE"] for row in read(folder, "patients.csv")}
    diabetic = {row["PATIENT"] for row in read(folder, "conditions.csv") if row["CODE"] == "44054006"}
    first_metformin = {}
    for row in read(folder, "medications.csv"):
        if "metformin" in row["DESCRIPTION"].lower():
            day, patient = row["START"][:10], row["PATIENT"]
            first_metformin[patient] = min(day, first_metformin.get(patient, day))

    def is_adult(patient):
        birth, start = births[patient], first_metformin[patient]
        # ISO dates compare correctly as text: is the 18th birthday on or before the start day?
        return f"{int(birth[:4]) + 18}{birth[4:]}" <= start

    matched = set()
    for row in read(folder, "observations.csv"):
        patient = row["PATIENT"]
        if (row["CODE"] == "4548-4" and patient in first_metformin and patient in diabetic and patient in births
                and row["DATE"][:10] > first_metformin[patient] and float(row["VALUE"]) > 5.7 and is_adult(patient)):
            matched.add(patient)
    print(f"Independent answer: {len(matched)}")


if __name__ == "__main__":
    main(sys.argv[1])
