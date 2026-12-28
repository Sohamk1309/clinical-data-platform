"""Turn a prescription label into its generic drug name.

"24 HR Metformin hydrochloride 500 MG Extended Release Oral Tablet" -> "metformin"
"Amoxicillin 250 MG / Clavulanate 125 MG Oral Tablet"              -> "amoxicillin / clavulanate"
"""
from __future__ import annotations

import csv
import re

from .config import RULES_DIR

SEPARATOR = " / "

_UNIT = r"(?:MG|MCG|UNT|ML|ACTUAT|HR|DAY|MEQ)"
_NOISE = [
    r"\[[^\]]*\]",                                        # brand in brackets
    r"\bNDA\d+\b",                                        # licence number
    rf"\b\d[\d.,]*\s*{_UNIT}(?:\s*/\s*[\d.]*\s*{_UNIT})?\b",  # strength, volume or duration
    r"\b(?:abuse-deterrent|extended release|delayed release|metered dose|dry powder|prefilled|"
    r"injectable|injection|injector|auto-injector|inhaler|inhalation|inhalant|oral|topical|mucosal|"
    r"chewable|transdermal|vaginal|tablet|capsule|solution|suspension|cream|spray|syringe|pen|patch|"
    r"system|drug implant)\b",
    r"\b(?:hydrochloride|hydrocholoride|hydrobromide|sodium|potassium|sulfate|acetate|succinate|"
    r"maleate|bitartrate|propionate|bromide|monohydrate|macrocrystals|modified|porcine|citrate|"
    r"tartrate|besylate|calcium)\b",
]
# In these the salt is the medicine itself, so it must not be stripped.
_KEEP_WHOLE = ("sodium chloride", "calcium carbonate", "ferrous sulfate")


def _load_brands() -> dict:
    with open(RULES_DIR / "brand_names.csv", newline="", encoding="utf-8") as handle:
        return {row["label_contains"].lower(): row["generic_name"] for row in csv.DictReader(handle)}


_BRANDS = _load_brands()


def generic_name(label: str) -> str:
    lowered = label.lower()
    for brand, generic in _BRANDS.items():
        if re.search(rf"\b{re.escape(brand)}\b", lowered):
            return generic
    text = lowered
    for index, phrase in enumerate(_KEEP_WHOLE):
        text = text.replace(phrase, f"keep{index}x")
    for pattern in _NOISE:
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    parts = []
    for part in text.split("/"):
        for index, phrase in enumerate(_KEEP_WHOLE):
            part = part.replace(f"keep{index}x", phrase)
        part = re.sub(r"\s+", " ", part).strip(" -,.")
        if part and part not in parts:
            parts.append(part)
    return SEPARATOR.join(parts) or lowered
