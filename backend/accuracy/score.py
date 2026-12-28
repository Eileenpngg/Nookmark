"""How a single identify answer is scored against the labels in cases.csv.

Columns of cases.csv (one row per screenshot):
  image       file name in accuracy/images/
  country     MY or SG
  true_type   the correct product type (rows with this empty are skipped: not labelled yet)
  must_words  words the search phrase must contain to find this product.
              ";" separates required words, "|" separates accepted alternatives.
              "basket; seagrass|rattan|wicker" = must say basket AND one of seagrass/rattan/wicker.
              A trailing "s" is accepted ("basket" also matches "baskets").
              Put the product noun first ("basket"): the item name must contain the first
              group (name_ok), so the name says what the thing is.
  true_brand  the brand if it is visible in the screenshot; "none" if no brand is visible
              (then the model must say null); empty = don't score brand for this row
  exact_url   shop link of the exact product, if you found it (used later for search hit rate)
  notes       anything
"""

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from app.enums import ProductType
from app.vision import Identification

FIELDS = ["image", "country", "true_type", "must_words", "true_brand", "exact_url", "notes"]


@dataclass(frozen=True)
class Case:
    image: str
    country: str
    true_type: ProductType
    must_words: list[list[str]]
    true_brand: str  # "" = not scored, "none" = no brand visible
    exact_url: str


class BadLabel(ValueError):
    pass


def load_cases(path: Path) -> tuple[list[Case], int]:
    """Labelled cases, and how many rows were skipped because they're not labelled yet."""
    cases, skipped = [], 0
    with path.open(newline="", encoding="utf-8") as f:
        for line, row in enumerate(csv.DictReader(f), start=2):
            if not (row.get("true_type") or "").strip():
                skipped += 1
                continue
            try:
                true_type = ProductType(row["true_type"].strip().lower())
            except ValueError:
                raise BadLabel(f"line {line}: unknown true_type {row['true_type']!r}") from None
            if row.get("country", "").strip().upper() not in ("MY", "SG"):
                raise BadLabel(f"line {line}: country must be MY or SG")
            must_words = parse_must_words(row.get("must_words") or "")
            if not must_words:
                raise BadLabel(f"line {line}: must_words is empty")
            cases.append(Case(
                image=row["image"].strip(),
                country=row["country"].strip().upper(),
                true_type=true_type,
                must_words=must_words,
                true_brand=(row.get("true_brand") or "").strip(),
                exact_url=(row.get("exact_url") or "").strip(),
            ))
    return cases, skipped


def parse_must_words(spec: str) -> list[list[str]]:
    groups = [[alt.strip().lower() for alt in group.split("|") if alt.strip()]
              for group in spec.split(";")]
    return [g for g in groups if g]


def phrase_matches(phrase: str, must_words: list[list[str]]) -> bool:
    text = phrase.lower()
    return all(
        any(re.search(rf"\b{re.escape(alt)}(e?s)?\b", text) for alt in group)
        for group in must_words
    )


def brand_result(true_brand: str, predicted: str | None) -> str | None:
    """correct / missed (said null) / wrong (other brand) / invented (named one that isn't there)."""
    if not true_brand:
        return None
    if true_brand.lower() == "none":
        return "correct" if not predicted else "invented"
    if not predicted:
        return "missed"
    # Compare letters and digits only: "De'Longhi" = "DeLonghi" = "de longhi".
    letters = lambda s: re.sub(r"[\W_]", "", s.casefold())  # noqa: E731
    return "correct" if letters(true_brand) in letters(predicted) else "wrong"


def score(case: Case, answer: Identification) -> dict:
    return {
        "type_ok": answer.product_type == case.true_type,
        # The name says what the product is (the first must_words group, e.g. "lamp|light").
        "name_ok": phrase_matches(answer.item_name, case.must_words[:1]),
        # Not judged, only reported: v1 wrote listing titles ("DeLonghi La Specialista
        # espresso machine"), later prompts plain names ("espresso machine").
        "name_words": len(answer.item_name.split()),
        "phrase1_ok": phrase_matches(answer.search_phrases[0], case.must_words),
        "any_phrase_ok": any(phrase_matches(p, case.must_words) for p in answer.search_phrases),
        "brand": brand_result(case.true_brand, answer.brand),
    }


def summarise(scores: list[dict], errors: int) -> dict:
    """Percentages are of the cases the model answered; errors are counted separately."""
    n = len(scores)

    def pct(key: str) -> float | None:
        return round(100 * sum(s[key] for s in scores) / n, 1) if n else None

    brand = [s["brand"] for s in scores if s["brand"] is not None]
    return {
        "answered": n,
        "errors": errors,
        "type_accuracy_pct": pct("type_ok"),
        "name_hit_pct": pct("name_ok"),
        "name_words_avg": round(sum(s["name_words"] for s in scores) / n, 1) if n else None,
        "phrase1_hit_pct": pct("phrase1_ok"),
        "any_phrase_hit_pct": pct("any_phrase_ok"),
        "brand_scored": len(brand),
        "brand_correct": brand.count("correct"),
        "brand_missed": brand.count("missed"),
        "brand_wrong": brand.count("wrong"),
        "brand_invented": brand.count("invented"),  # named a brand that isn't in the picture
    }
