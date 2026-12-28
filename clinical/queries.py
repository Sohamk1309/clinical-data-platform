"""Step 4. Count patients in the private database. Only counts ever leave this module."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import List, Literal, Optional

import duckdb
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .config import MAX_STORED_AGE, MIN_COUNT
from .drugs import SEPARATOR
from .overlap import OverlapGuard

REFUSAL = f"Fewer than {MIN_COUNT} patients match, so this count is withheld to protect them."
TOO_CLOSE = (f"This group differs from one already answered by fewer than {MIN_COUNT} patients. "
             "Comparing the two counts could reveal those people, so this count is withheld.")
OPERATORS = {"above": ">", "at_least": ">=", "below": "<", "at_most": "<="}


class _Strict(BaseModel):
    # Unknown fields such as patient_id or name are an error, never silently ignored.
    model_config = ConfigDict(extra="forbid")


class StartEvent(_Strict):
    """The moment that 'aged' and 'after' refer to: the first start of a drug or diagnosis."""
    kind: Literal["drug", "diagnosis"]
    value: str = Field(min_length=1, max_length=200, description="Generic drug name or SNOMED code")


class LabFilter(_Strict):
    code: str = Field(min_length=1, max_length=50, description="LOINC code")
    comparison: Literal["above", "at_least", "below", "at_most"] = "above"
    value: float = Field(allow_inf_nan=False)
    timing: Literal["any", "before_start", "after_start"] = "any"


class CountRequest(_Strict):
    """Everything listed must be true for a patient to be counted."""
    start_event: Optional[StartEvent] = None
    min_age: Optional[int] = Field(default=None, ge=0, le=MAX_STORED_AGE)
    max_age: Optional[int] = Field(default=None, ge=0, lt=MAX_STORED_AGE)
    sex: Optional[Literal["F", "M"]] = None
    diagnoses: List[str] = Field(default_factory=list, max_length=5)
    drugs: List[str] = Field(default_factory=list, max_length=5)
    labs: List[LabFilter] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def _needs_start_event(self):
        uses_age = self.min_age is not None or self.max_age is not None
        if self.start_event is None and (uses_age or any(lab.timing != "any" for lab in self.labs)):
            raise ValueError("Age and before/after filters need a start event, such as a first metformin prescription.")
        return self


RESEARCH_QUESTION = CountRequest(
    start_event=StartEvent(kind="drug", value="metformin"),
    min_age=18,
    diagnoses=["44054006"],
    labs=[LabFilter(code="4548-4", comparison="above", value=5.7, timing="after_start")],
)
RESEARCH_QUESTION_TEXT = ("How many patients aged 18 or over when they started metformin, with type 2 diabetes, "
                          "had at least one HbA1c above 5.7% after their first metformin date?")


class PatientCounter:
    def __init__(self, database: Path, guard: Optional[OverlapGuard] = None):
        self._con = duckdb.connect(str(database), read_only=True)
        self._guard = guard
        self._lock = threading.Lock()

    def close(self) -> None:
        self._con.close()

    def count(self, request: CountRequest) -> dict:
        steps = self._group_at_each_step(request)
        final_group = steps[-1][1]
        if len(final_group) < MIN_COUNT:
            return _refused("too_few", REFUSAL)
        with self._lock:  # Two questions at once must not both slip past the comparison.
            if self._guard and not self._guard.allows(final_group):
                return _refused("too_close", TOO_CLOSE)
            shown = _safe_steps(steps, self._guard)
            if self._guard:
                for _, group in shown:
                    if group is not None:
                        self._guard.remember(group)
        return {"status": "ok", "count": len(final_group), "reason": None, "message": None,
                "steps": [{"label": label, "count": None if group is None else len(group)} for label, group in shown]}

    def _group_at_each_step(self, request: CountRequest) -> list:
        """Add one filter at a time. Returns (label, matching patient IDs) after each, for use in this module only."""
        source, params, filters = "FROM patients p", [], []
        if request.start_event:
            event = request.start_event
            table, match = ("medications", _DRUG_MATCH) if event.kind == "drug" else ("conditions", "code = ?")
            source = f"""FROM patients p JOIN (SELECT patient_id, min(start_date) AS start_date,
                arg_min(age_at_start, start_date) AS age FROM {table} WHERE {match} GROUP BY 1) s USING (patient_id)"""
            params = [event.value]
            label = f"Started {event.value}" if event.kind == "drug" else f"Diagnosed with {self._name(event.value)}"
            filters.append((label, "TRUE", []))
        filters += self._filters(request)

        steps = [("All patients", self._patients("FROM patients p", "TRUE", []))]
        where, values = [], []
        for label, condition, condition_values in filters:
            where.append(condition)
            values += condition_values
            steps.append((label, self._patients(source, " AND ".join(where), params + values)))
        return steps

    def _patients(self, source: str, where: str, params: list) -> frozenset:
        rows = self._con.cursor().execute(f"SELECT p.patient_id {source} WHERE {where}", params).fetchall()
        return frozenset(patient for (patient,) in rows)

    def _filters(self, request: CountRequest) -> list:
        filters = []
        if request.sex:
            filters.append(("Women" if request.sex == "F" else "Men", "p.sex = ?", [request.sex]))
        if request.min_age is not None:
            filters.append((f"Aged {request.min_age} or over at that time", "s.age >= ?", [request.min_age]))
        if request.max_age is not None:
            filters.append((f"Aged {request.max_age} or under at that time", "s.age <= ?", [request.max_age]))
        for code in request.diagnoses:
            filters.append((f"Has {self._name(code)}",
                            "EXISTS (SELECT 1 FROM conditions c WHERE c.patient_id = p.patient_id AND c.code = ?)", [code]))
        for drug in request.drugs:
            filters.append((f"Prescribed {drug}",
                            f"EXISTS (SELECT 1 FROM medications m WHERE m.patient_id = p.patient_id AND {_DRUG_MATCH})", [drug]))
        for lab in request.labs:
            # Strictly later or earlier day: a test on the start day itself counts as neither.
            timing = {"any": "", "after_start": "AND o.date > s.start_date", "before_start": "AND o.date < s.start_date"}[lab.timing]
            when = {"any": "", "after_start": " afterwards", "before_start": " beforehand"}[lab.timing]
            filters.append((f"{self._name(lab.code)} {lab.comparison.replace('_', ' ')} {lab.value:g}{when}",
                            f"""EXISTS (SELECT 1 FROM observations o WHERE o.patient_id = p.patient_id AND o.code = ?
                                AND o.value_number {OPERATORS[lab.comparison]} ? {timing})""", [lab.code, lab.value]))
        return filters

    def _name(self, code: str) -> str:
        """A readable name, but only for codes the catalog already shows. Rare codes stay as typed."""
        known = {item["code"]: item["name"] for kind in ("diagnoses", "labs") for item in self.catalog()[kind]}
        return known.get(code, code)

    def catalog(self) -> dict:
        """What can be asked about, by name. Anything seen in fewer than MIN_COUNT patients is left out.

        No counts are listed, because every count must go through the checks in count().
        """
        if not hasattr(self, "_catalog"):
            con = self._con.cursor()
            by_code = """SELECT code, mode(name) AS name {extra} FROM {table} {where}
                GROUP BY code HAVING count(DISTINCT patient_id) >= ? ORDER BY name, code"""
            diagnoses = con.execute(by_code.format(extra="", table="conditions", where=""), [MIN_COUNT]).fetchall()
            labs = con.execute(by_code.format(extra=", any_value(unit)", table="observations",
                                              where="WHERE value_number IS NOT NULL"), [MIN_COUNT]).fetchall()
            drugs = con.execute(f"""SELECT drug FROM (
                SELECT patient_id, unnest(string_split(drug, '{SEPARATOR}')) AS drug FROM medications)
                GROUP BY 1 HAVING count(DISTINCT patient_id) >= ? ORDER BY 1""", [MIN_COUNT]).fetchall()
            self._catalog = {
                "diagnoses": [{"code": code, "name": name} for code, name in diagnoses],
                "drugs": [{"name": name} for (name,) in drugs],
                "labs": [{"code": code, "name": name, "unit": unit} for code, name, unit in labs],
                "minimum_count": MIN_COUNT,
            }
        return self._catalog


# Matches one ingredient, so a combination pill counts for each drug inside it.
_DRUG_MATCH = f"list_contains(string_split(drug, '{SEPARATOR}'), lower(?))"


def _refused(reason: str, message: str) -> dict:
    return {"status": "refused", "count": None, "reason": reason, "message": message, "steps": []}


def _safe_steps(steps: list, guard: Optional[OverlapGuard] = None) -> list:
    """Hide a step (group becomes None) when its size could reveal a small group.

    Showing 78 then 76 would describe 2 people, so a step is hidden when the gap to the next shown
    step is 1 to 9 patients, or when it is too close to a group shown for an earlier question.
    """
    shown, next_group = [steps[-1]], steps[-1][1]
    for label, group in reversed(steps[:-1]):
        too_small_a_gap = 0 < len(group) - len(next_group) < MIN_COUNT
        if too_small_a_gap or (guard and not guard.allows(group)):
            shown.append((label, None))
        else:
            shown.append((label, group))
            next_group = group
    return shown[::-1]
