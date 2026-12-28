"""The query API and the web page. Every response is a count, a refusal or a summary."""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .bad_inputs import run_bad_input_tests
from .config import DATABASE_NAME, REPORT_NAME, STATIC_DIR
from .overlap import OverlapGuard
from .queries import RESEARCH_QUESTION, RESEARCH_QUESTION_TEXT, CountRequest, PatientCounter


def create_app(output_dir: Path, overlap_check: bool = True) -> FastAPI:
    app = FastAPI(title="Mini Clinical Data Platform", description="Counts of patients. Never individual records.")
    counter = PatientCounter(output_dir / DATABASE_NAME, OverlapGuard() if overlap_check else None)
    # The published answer goes first, so later questions are always compared with it.
    published_answer = counter.count(RESEARCH_QUESTION)
    report = json.loads((output_dir / REPORT_NAME).read_text(encoding="utf-8"))

    @app.get("/api/catalog", summary="Diagnoses, drugs and lab tests you can ask about")
    def catalog() -> dict:
        return counter.catalog()

    @app.post("/api/count", summary="Count patients who match every filter")
    def count(request: CountRequest) -> dict:
        return counter.count(request)

    @app.get("/api/research-question", summary="The hackathon question and its answer")
    def research_question() -> dict:
        return {"question": RESEARCH_QUESTION_TEXT, "request": RESEARCH_QUESTION.model_dump(), **published_answer}

    @app.get("/api/report", summary="What the pipeline changed, removed and checked")
    def data_report() -> dict:
        return report

    @app.post("/api/bad-inputs", summary="Run the bad input tests now, on made-up patients")
    def bad_inputs() -> list:
        return run_bad_input_tests()

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return app
