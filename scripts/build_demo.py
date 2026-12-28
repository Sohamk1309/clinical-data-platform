"""Build docs/: a copy of the web page for GitHub Pages that needs no server and holds no patient rows.

It saves the answers to a fixed list of questions. Every answer comes from the same guarded counter
as the live system, asked in one session, so unsafe counts are refused here too.
Usage: python scripts/build_demo.py   (after a full pipeline run)
"""
import json
import shutil
import sys
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from clinical.api import create_app  # noqa: E402
from clinical.config import DEFAULT_OUTPUT_DIR, STATIC_DIR  # noqa: E402

DOCS = ROOT / "docs"
BANNER = ('<p class="demo-note">Online demo. Answers and test results were saved from a real run, and no patient rows are '
          'stored here. <a href="https://github.com/Sohamk1309/clinical-data-platform">Run the project</a> to ask any question.</p>')


def research(value=5.7, comparison="above", age=18, **extra):
    return {"start_event": {"kind": "drug", "value": "metformin"}, "min_age": age, "diagnoses": ["44054006"],
            "labs": [{"code": "4548-4", "comparison": comparison, "value": value, "timing": "after_start"}], **extra}


def questions():
    yield research()
    # The examples on the page.
    yield {"diagnoses": ["88805009", "127013003"]}
    yield {"sex": "F", "labs": [{"code": "8480-6", "comparison": "at_least", "value": 140, "timing": "any"}]}
    yield research(age=85, sex="F", drugs=["digoxin"])
    yield research(comparison="at_least")
    # Small edits a visitor is likely to try.
    for value, comparison, sex in product((5.7, 6, 6.5, 7), ("above", "at_least"), (None, "F", "M")):
        yield research(value, comparison, **({"sex": sex} if sex else {}))
    for age in (30, 40, 50, 60, 65):
        yield research(age=age)


def saved_key(question):
    return json.dumps(question, sort_keys=True, separators=(",", ":"))


def main():
    client = TestClient(create_app(DEFAULT_OUTPUT_DIR))
    answers = {}
    for question in questions():
        if saved_key(question) not in answers:
            answers[saved_key(question)] = client.post("/api/count", json=question).json()
    saved = {"/api/catalog": client.get("/api/catalog").json(), "/api/report": client.get("/api/report").json(),
             "/api/bad-inputs": client.post("/api/bad-inputs").json(), "answers": answers}

    shutil.rmtree(DOCS, ignore_errors=True)
    shutil.copytree(STATIC_DIR, DOCS)
    shutil.copy(ROOT / "scripts" / "demo.js", DOCS / "demo.js")
    (DOCS / "demo-data.js").write_text(f"const SAVED = {json.dumps(saved)};\n", encoding="utf-8")
    (DOCS / ".nojekyll").touch()
    script = (DOCS / "app.js").read_text(encoding="utf-8")
    (DOCS / "app.js").write_text(script.replace("Run the bad input tests again", "Show the bad input tests again"), encoding="utf-8")
    page = (DOCS / "index.html").read_text(encoding="utf-8")
    edits = {
        'href="/static/style.css"': 'href="style.css"',
        '<script src="/static/app.js">': '<script src="demo-data.js"></script>\n<script src="demo.js"></script>\n<script src="app.js">',
        "<main>": f"<main>\n  {BANNER}",
        ' Full API reference at <a href="/docs">/docs</a>.': "",
        "and runs the real pipeline on them now.": "and runs the real pipeline on them. The online demo shows the results of the last run.",
        ">Run the bad input tests<": ">Show the bad input tests<",
    }
    for old, new in edits.items():
        if old not in page:
            raise SystemExit(f"index.html changed, update build_demo.py: {old}")
        page = page.replace(old, new)
    (DOCS / "index.html").write_text(page, encoding="utf-8")
    print(f"Saved {len(answers)} answers in {DOCS}")


if __name__ == "__main__":
    main()
