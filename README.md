# Mini Clinical Data Platform

Turns four raw patient CSV files into one clean, private dataset that answers count questions, never individual records.

**Research question:** how many patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one HbA1c above 5.7% after their first metformin date?
**Answer on the hackathon data: 66**

**Online demo:** https://sohamk1309.github.io/clinical-data-platform/ (saved counts and test results only, no patient rows)

## Set up (once)

Needs Python 3.10 or newer.

```bash
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Run

Unzip the hackathon data anywhere, then:

```bash
python run.py --data-dir path/to/coherent-clinical-data-csv --serve
```

This runs the whole pipeline (about 30 seconds), prints the answer and opens the web page at http://127.0.0.1:8000. It works on any folder with the same four files.

| Command | What it does |
|---|---|
| `python run.py --data-dir DIR` | Run the pipeline only |
| `python run.py --serve` | Open the page on the last results |
| `python run.py --bad-inputs` | Run the 13 bad input tests |
| `python run.py --data-dir DIR --output-dir unshifted --no-date-shift` | Keep real dates, to compare the answer |
| `python run.py --serve --no-overlap-check` | Answer questions even if they are very close to earlier ones (supervised use) |
| `python scripts/verify_answer.py DIR` | Recompute the answer from raw files without the pipeline |
| `python scripts/build_demo.py` | Rebuild the online demo in `docs/` from the last results |
| `python -m pytest` | Run all tests |

## What you get in `output/`

- `clinical.duckdb`: the private dataset
- `rejected_rows.csv`: every removed row, by file, row number and reason
- `report.json`: rows affected by each rule, the answer and the leak scan result

`output/` and `.secret_key` are private to your machine. Do not share them. The key is created on the first run, or set `CLINICAL_SECRET_KEY` (32 characters or more). The same key always gives the same made-up IDs.

## How it works

| Step | File | Job |
|---|---|---|
| 1 | `clinical/ingest.py` | Load everything as text and log rows with the wrong shape |
| 2 | `clinical/normalize.py`, `drugs.py`, `rules/` | Fix or reject dates, names, units, repeats, blanks and unknown patients |
| 3 | `clinical/privacy.py` | Made-up IDs and shifted dates |
| 4 | `clinical/queries.py`, `api.py` | Counts only, refused under 10 |
| 5 | `clinical/overlap.py` | Refuse a group that differs from an earlier one by 1 to 9 patients |
| Check | `clinical/leak_scan.py` | Search every output for original identifiers and unapproved columns before publishing |
| Tests | `clinical/bad_inputs.py`, `tests/` | Bad inputs, edge cases and privacy |

Raw data exists only in a temporary folder that is deleted after each run, even a failed one.

## Ask through the API

```bash
curl -X POST http://127.0.0.1:8000/api/count -H "Content-Type: application/json" -d '{
  "start_event": {"kind": "drug", "value": "metformin"},
  "min_age": 18,
  "diagnoses": ["44054006"],
  "labs": [{"code": "4548-4", "comparison": "above", "value": 5.7, "timing": "after_start"}]
}'
```

A count can be refused for two reasons: `too_few` (under 10 patients) or `too_close` (it differs from an earlier answer by 1 to 9 patients). The research question is always answered first, so changing "above 5.7" to "at or above 5.7" is refused.

Interactive reference: http://127.0.0.1:8000/docs

## Credits

Data: Coherent Data Set, MITRE, CC BY 4.0. All patients are synthetic. The data is not included here. Font: Atkinson Hyperlegible (licence in `clinical/static/fonts/`).
