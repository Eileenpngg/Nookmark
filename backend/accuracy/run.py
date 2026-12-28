"""Run identify on every labelled screenshot and score it.

    cd backend
    uv run python -m accuracy.run --label baseline
    uv run python -m accuracy.run --label v1-rerun --prompt v1   # an earlier prompt version

Calls the real Groq API (key from .env). Answers are cached by image + exact request
settings (model, prompt, schema, temperature), so re-running costs nothing, and changing
the prompt automatically re-asks the model. Results go to accuracy/runs/.
"""

import argparse
import csv
import hashlib
import json
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from app import vision
from app.config import settings
from app.images import InvalidImage, prepare_image
from app.vision import Identification, RateLimited, VisionError, identify, settings_hash

from accuracy.prompts import CURRENT, PROMPTS
from accuracy.score import Case, load_cases, score, summarise

HERE = Path(__file__).parent
MAX_WAITS = 5  # rate-limit waits per image before giving up on it


def ask(jpeg: bytes, cache_dir: Path, identify_fn: Callable[[bytes], Identification],
        sleep: Callable[[float], None]) -> Identification:
    key = hashlib.sha256(jpeg).hexdigest()[:16] + "-" + settings_hash()
    cached = cache_dir / f"{key}.json"
    if cached.exists():
        return Identification.model_validate_json(cached.read_text())
    for _ in range(MAX_WAITS):
        try:
            answer = identify_fn(jpeg)
            break
        except RateLimited as err:
            wait = min(err.retry_after, 90) + 1
            print(f"  rate limited, waiting {wait}s", file=sys.stderr)
            sleep(wait)
    else:
        raise VisionError("still rate limited")
    cache_dir.mkdir(parents=True, exist_ok=True)
    cached.write_text(answer.model_dump_json())
    return answer


def run(cases: list[Case], images_dir: Path, cache_dir: Path,
        identify_fn: Callable[[bytes], Identification] = identify,
        sleep: Callable[[float], None] = time.sleep) -> tuple[list[dict], dict]:
    rows, scores, errors = [], [], 0
    for i, case in enumerate(cases, start=1):
        print(f"[{i}/{len(cases)}] {case.image}", file=sys.stderr)
        row = {"image": case.image, "true_type": case.true_type.value}
        try:
            jpeg = prepare_image((images_dir / case.image).read_bytes())
            answer = ask(jpeg, cache_dir, identify_fn, sleep)
        except (OSError, InvalidImage, VisionError) as err:
            errors += 1
            rows.append({**row, "error": str(err)})
            continue
        result = score(case, answer)
        scores.append(result)
        rows.append({
            **row,
            "type": answer.product_type.value, "type_ok": result["type_ok"],
            "item_name": answer.item_name, "name_ok": result["name_ok"], "name_words": result["name_words"],
            "phrase1": answer.search_phrases[0], "phrase1_ok": result["phrase1_ok"],
            "other_phrases": " | ".join(answer.search_phrases[1:]),
            "any_phrase_ok": result["any_phrase_ok"],
            "brand": answer.brand or "", "brand_result": result["brand"] or "",
            "error": "",
        })
    return rows, summarise(scores, errors)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--label", required=True, help='name for this run, e.g. "baseline"')
    parser.add_argument("--cases", type=Path, default=HERE / "cases.csv")
    parser.add_argument("--prompt", choices=sorted(PROMPTS), default=CURRENT,
                        help=f"prompt version (accuracy/prompts.py); default {CURRENT}, the current one")
    args = parser.parse_args()

    cases, skipped = load_cases(args.cases)
    if not cases:
        sys.exit(f"No labelled cases in {args.cases} ({skipped} rows still need labels).")
    # The prompt is part of the settings fingerprint, so each version has its own cache.
    vision.SYSTEM_PROMPT = PROMPTS[args.prompt]
    rows, summary = run(cases, HERE / "images", HERE / "cache")

    summary = {
        "label": args.label,
        "date": datetime.now().isoformat(timespec="seconds"),
        "model": settings.groq_model,
        "prompt": args.prompt,
        "settings_hash": settings_hash(),
        "cases": len(cases),
        "skipped_unlabelled": skipped,
        **summary,
    }
    out = HERE / "runs" / f"{datetime.now():%Y-%m-%d}-{args.label}"
    out.parent.mkdir(exist_ok=True)
    out.with_suffix(".json").write_text(json.dumps(summary, indent=2) + "\n")
    with out.with_suffix(".csv").open("w", newline="", encoding="utf-8") as f:
        fields = ["image", "true_type", "type", "type_ok", "item_name", "name_ok", "name_words",
                  "phrase1", "phrase1_ok",
                  "other_phrases", "any_phrase_ok", "brand", "brand_result", "error"]
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)

    print(json.dumps(summary, indent=2))
    print(f"\nPer-image results: {out.with_suffix('.csv')}")


if __name__ == "__main__":
    main()
