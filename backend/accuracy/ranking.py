"""Does our ranking put a right product in the top 3, and is it better than Google's own order?

    cd backend
    uv run python -m accuracy.ranking [--label grouped]

For every labelled screenshot: take the model's saved answer (run accuracy.run first), search
Google Shopping with the same phrase the extension sends, rank the results with the app's own
code, and mark each product by its title:
- right: the title contains all the case's must_words ("lamp" and "mushroom" and "white")
- kind:  the title contains the first group only, the product noun ("lamp")

"photo" and "nookmark" show each product once, as the app does (app.shopping.group_products);
"google" is Google's own list, untouched. "nookmark" also puts the model's brand first.

Search results and photos are saved in accuracy/cache/ (git-ignored), so only the first run
uses SerpApi searches (one per screenshot) and every rerun compares the same products.
Never calls the vision model. Results go to accuracy/runs/.
"""

import argparse
import csv
import hashlib
import json
import re
import sys
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from accuracy.prompts import CURRENT
from accuracy.run import ask
from accuracy.score import Case, load_cases, phrase_matches
from app import matching, shopping
from app.config import settings
from app.enums import Country
from app.images import prepare_image
from app.safe_fetch import fetch_photo
from app.shopping import Product, ShoppingError
from app.vision import Identification, VisionError

HERE = Path(__file__).parent
TOP = matching.TOP
ORDERS = ["google", "photo", "nookmark"]  # Google's order; photo only; photo + description, brand first (live)


def saved_answer(jpeg: bytes, cache_dir: Path) -> Identification:
    def not_saved(_: bytes) -> Identification:
        raise VisionError("no saved answer: run accuracy.run first")
    return ask(jpeg, cache_dir, not_saved, sleep=lambda _: None)


def query_for(answer: Identification) -> str:
    """The same as googleQuery() in extension/background.js."""
    if answer.brand and answer.brand.strip():
        words: dict[str, str] = {}
        for word in f"{answer.brand} {answer.colour} {answer.item_name}".split():
            words.setdefault(word.lower(), word)
        return " ".join(words.values())[:100].strip()
    return answer.search_phrases[0].strip()[:100]


def description_for(answer: Identification) -> str:
    """The same as describe() in extension/background.js."""
    return " ".join(p for p in (answer.colour, answer.material, answer.item_name) if p)[:matching.MAX_DESCRIPTION]


def names_for(answer: Identification) -> list[str]:
    """The same as titleNames() in extension/background.js, for the model's own phrase."""
    return [answer.brand] if answer.brand else []


def products_for(query: str, country: Country, cache_dir: Path,
                 search: Callable[[dict], dict]) -> list[Product]:
    key = hashlib.sha256(shopping.cache_key(query, country).encode()).hexdigest()[:16]
    saved = cache_dir / "shopping" / f"{key}.json"
    if saved.exists():
        return [Product.model_validate(p) for p in json.loads(saved.read_text())]
    products = shopping.parse_products(
        search({"engine": "google_shopping", "q": query, "hl": "en", **shopping.WHERE[country]}))
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(json.dumps([p.model_dump(mode="json") for p in products]))
    return products


def saving_download(cache_dir: Path, download: Callable[[str], bytes]) -> Callable[[str], bytes]:
    """Google's photo links stop working after a while, so keep the photos too."""
    folder = cache_dir / "photos"
    folder.mkdir(parents=True, exist_ok=True)

    def get(url: str) -> bytes:
        saved = folder / f"{hashlib.sha256(url.encode()).hexdigest()[:24]}.jpg"
        if not saved.exists():
            saved.write_bytes(download(url))
        return saved.read_bytes()
    return get


def order_by(jpeg: bytes, products: list[Product], description: str | None,
             download: Callable[[str], bytes], names: list[str] | None = None) -> list[Product]:
    firsts = [group[0] for group in shopping.group_products(products)]
    scored = matching.best(jpeg, [p.image for p in firsts], description, download)
    return [firsts[s.index] for s in shopping.named_first(scored, [p.title for p in firsts], names or [])]


def mark(case: Case, products: list[Product]) -> dict:
    """How good the top 3 of this order is."""
    top = products[:TOP]
    right = [phrase_matches(p.title, case.must_words) for p in top]
    kind = [phrase_matches(p.title, case.must_words[:1]) for p in top]
    return {"titles": [p.title for p in top], "first_right": right[:1] == [True],
            "any_right": any(right), "right": sum(right), "kind": sum(kind), "shown": len(top),
            "repeats": len(top) > len({p.title.casefold() for p in top})}


def run(cases: list[Case], images_dir: Path, cache_dir: Path,
        search: Callable[[dict], dict] = shopping._serpapi,
        download: Callable[[str], bytes] = fetch_photo) -> list[dict]:
    get = saving_download(cache_dir, download)
    rows = []
    for i, case in enumerate(cases, start=1):
        print(f"[{i}/{len(cases)}] {case.image}", file=sys.stderr)
        try:
            jpeg = prepare_image((images_dir / case.image).read_bytes())
            answer = saved_answer(jpeg, cache_dir)
            products = products_for(query_for(answer), Country(case.country), cache_dir, search)
        except (OSError, VisionError, ShoppingError) as err:
            rows.append({"image": case.image, "error": str(err)})
            continue
        rows.append({
            "image": case.image, "query": query_for(answer), "error": "", "found": len(products),
            # The most any order could do: right products anywhere in Google's results.
            "right_in_results": sum(phrase_matches(p.title, case.must_words) for p in products),
            "google": mark(case, products),
            "photo": mark(case, order_by(jpeg, products, None, get)),
            "nookmark": mark(case, order_by(jpeg, products, description_for(answer), get, names_for(answer))),
        })
    return rows


def summarise(rows: list[dict]) -> dict:
    done = [r for r in rows if not r["error"]]

    def order(name: str) -> dict:
        marks = [r[name] for r in done]
        return {
            "first_right": sum(m["first_right"] for m in marks),
            "any_right_in_top_3": sum(m["any_right"] for m in marks),
            "right_products": sum(m["right"] for m in marks),
            "right_kind_products": sum(m["kind"] for m in marks),
            "products_shown": sum(m["shown"] for m in marks),
            "repeated_title_in_top_3": sum(m["repeats"] for m in marks),
        }
    return {
        "screenshots": len(done),
        "errors": len(rows) - len(done),
        "possible": sum(r["right_in_results"] > 0 for r in done),  # had a right product to find at all
        **{name: order(name) for name in ORDERS},
        # Per screenshot: more right products in the top 3 than Google's order, fewer, or the same.
        "nookmark_vs_google": {
            "better": sum(r["nookmark"]["right"] > r["google"]["right"] for r in done),
            "same": sum(r["nookmark"]["right"] == r["google"]["right"] for r in done),
            "worse": sum(r["nookmark"]["right"] < r["google"]["right"] for r in done),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare our top 3 with Google's order")
    parser.add_argument("--label", type=lambda s: re.sub(r"[^\w-]", "", s), default="",
                        help="added to the results' file name, so an earlier run is kept")
    args = parser.parse_args()
    cases, _ = load_cases(HERE / "cases.csv")
    rows = run(cases, HERE / "images", HERE / "cache")
    summary = {
        "date": datetime.now().isoformat(timespec="seconds"),
        "vision_model": settings.groq_model, "prompt": CURRENT,
        "match_model": settings.match_model, "match_text_weight": settings.match_text_weight,
        **summarise(rows),
    }
    out = HERE / "runs" / f"{datetime.now():%Y-%m-%d}-ranking{'-' + args.label if args.label else ''}"
    out.with_suffix(".json").write_text(json.dumps(summary, indent=2) + "\n")
    with out.with_suffix(".csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["image", "query", "found", "right_in_results",
                         *(f"{o}_{x}" for o in ORDERS for x in ("right", "kind", "top3")), "error"])
        for r in rows:
            if r["error"]:
                writer.writerow([r["image"], *[""] * (3 + 3 * len(ORDERS)), r["error"]])
                continue
            writer.writerow([r["image"], r["query"], r["found"], r["right_in_results"],
                             *(x for o in ORDERS for x in (r[o]["right"], r[o]["kind"], " | ".join(r[o]["titles"]))), ""])
    print(json.dumps(summary, indent=2))
    print(f"\nPer-image results: {out.with_suffix('.csv')}")


if __name__ == "__main__":
    main()
