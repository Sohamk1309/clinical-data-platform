"""Rebuild clinical/rules/lab_units.csv: the one agreed unit for each lab code.

Development helper, run once. Usage: python scripts/make_unit_rules.py <data folder>
The output holds only lab codes, names and units, never patient data.
"""
import csv
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAME_UNIT = {r["from_unit"]: r["to_unit"] for r in csv.DictReader(open(ROOT / "clinical/rules/unit_spellings.csv"))}
# The lab code's own definition decides these, not the most common label in the file.
FIXED = {"10834-0": "g/dL", "33914-3": "mL/min/{1.73_m2}", "4548-4": "%"}

units, names = defaultdict(Counter), defaultdict(Counter)
for row in csv.DictReader(open(Path(sys.argv[1]) / "observations.csv", newline="")):
    if row["TYPE"] == "numeric" and row["UNITS"]:
        units[row["CODE"]][SAME_UNIT.get(row["UNITS"], row["UNITS"])] += 1
        names[row["CODE"]][row["DESCRIPTION"]] += 1
with open(ROOT / "clinical/rules/lab_units.csv", "w", newline="") as out:
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["code", "unit", "name"])
    for code in sorted(units):
        writer.writerow([code, FIXED.get(code) or units[code].most_common(1)[0][0], names[code].most_common(1)[0][0]])
