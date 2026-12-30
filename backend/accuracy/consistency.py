"""Ask the model about every labelled screenshot several times: how often does the answer change?

    cd backend
    uv run python -m accuracy.consistency              # 3 runs
    uv run python -m accuracy.consistency --runs 5

Run 1 is the accuracy test's saved answers; each later run has its own cache, so stopping
and starting again never asks twice. Uses the current prompt. Results go to accuracy/runs/.
"""

import argparse
import csv
import json
import sys
from datetime import datetime
from pathlib import Path

from accuracy.prompts import CURRENT
from accuracy.run import run
from accuracy.score import load_cases
from app.config import settings
from app.vision import settings_hash

HERE = Path(__file__).parent
ANSWERS = ["type", "brand", "item_name", "phrase1"]  # is the answer the same every time?
CHECKS = ["type_ok", "name_ok", "phrase1_ok", "any_phrase_ok", "brand_ok"]  # is it right every time?


def cache_for(run_number: int, cache_dir: Path) -> Path:
    return cache_dir if run_number == 1 else cache_dir / f"repeat-{run_number}"


def compare(runs: list[list[dict]]) -> tuple[list[dict], dict]:
    """runs: the rows of accuracy.run, once per run, in the same image order."""
    rows, incomplete = [], 0
    for answers in zip(*runs, strict=True):
        if any(a["error"] for a in answers):
            incomplete += 1  # can't say whether a missing answer would have been the same
            continue
        answers = [{**a, "brand_ok": a["brand_result"] in ("correct", "")} for a in answers]
        row = {"image": answers[0]["image"]}
        for field in ANSWERS:
            row[field] = " | ".join(a[field] or "none" for a in answers)
            row[f"{field}_same"] = len({a[field].strip().lower() for a in answers}) == 1
        for check in CHECKS:
            row[check] = sum(a[check] for a in answers)  # right in this many runs
        rows.append(row)
    n = len(runs)
    return rows, {
        "runs": n,
        "screenshots": len(rows),
        "incomplete": incomplete,
        "same_every_time": {f: sum(r[f"{f}_same"] for r in rows) for f in ANSWERS},
        "right": {c.removesuffix("_ok"): {
            "always": sum(r[c] == n for r in rows),
            "sometimes": sum(0 < r[c] < n for r in rows),
            "never": sum(r[c] == 0 for r in rows),
        } for c in CHECKS},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.runs < 2:
        parser.error("--runs must be at least 2")

    cases, _ = load_cases(HERE / "cases.csv")
    results = []
    for number in range(1, args.runs + 1):
        print(f"run {number} of {args.runs}", file=sys.stderr)
        results.append(run(cases, HERE / "images", cache_for(number, HERE / "cache")))
    rows, summary = compare([rows for rows, _ in results])
    summary = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "model": settings.groq_model,
        "prompt": CURRENT,
        "settings_hash": settings_hash(),
        **summary,
        "each_run": [{k: s[k] for k in ("answered", "type_accuracy_pct", "name_hit_pct", "phrase1_hit_pct",
                                        "any_phrase_hit_pct", "brand_correct", "brand_invented")}
                     for _, s in results],
    }
    out = HERE / "runs" / f"{datetime.now():%Y-%m-%d}-consistency"
    out.with_suffix(".json").write_text(json.dumps(summary, indent=2) + "\n")
    with out.with_suffix(".csv").open("w", newline="", encoding="utf-8") as f:
        fields = ["image", *(x for a in ANSWERS for x in (a, f"{a}_same")), *CHECKS]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps(summary, indent=2))
    print(f"\nPer-image results: {out.with_suffix('.csv')}")


if __name__ == "__main__":
    main()
