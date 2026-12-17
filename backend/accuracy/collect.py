"""Copy the screenshots of your saved items into the test set.

    cd backend
    NOOKMARK_TOKEN=nm_... uv run python -m accuracy.collect

Downloads each saved item's screenshot from the running API into accuracy/images/ and adds
a row to accuracy/cases.csv. The answer columns are left empty on purpose: you fill them in
yourself, so the labels aren't copied from what the model said. Only the shop link you
attached (exact_url) is filled in, because you chose it. Safe to run again: images already
in the test set are skipped.
"""

import argparse
import csv
import os
import sys
from pathlib import Path

import httpx2

from accuracy.score import FIELDS

HERE = Path(__file__).parent


def collect(api: str, images_dir: Path, cases_path: Path, client: httpx2.Client) -> int:
    images_dir.mkdir(parents=True, exist_ok=True)
    known = set()
    if cases_path.exists():
        with cases_path.open(newline="", encoding="utf-8") as f:
            known = {row["image"] for row in csv.DictReader(f)}

    response = client.get(f"{api}/items")
    response.raise_for_status()
    new_rows = []
    for item in sorted(response.json(), key=lambda i: i["id"]):
        name = f"item-{item['id']}.jpg"
        if not item["has_image"] or name in known:
            continue
        image = client.get(f"{api}/items/{item['id']}/image")
        image.raise_for_status()
        (images_dir / name).write_bytes(image.content)
        new_rows.append({"image": name, "country": item["country"] or "",
                         "exact_url": item["shop_url"] or ""})

    write_header = not cases_path.exists()
    with cases_path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerows(new_rows)
    return len(new_rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--api", default="http://localhost:8100")
    args = parser.parse_args()
    # From the environment, not a flag, so the token doesn't land in your shell history.
    token = os.environ.get("NOOKMARK_TOKEN")
    if not token:
        sys.exit("Set NOOKMARK_TOKEN (get one: python -m app.users script-token you@example.com).")
    with httpx2.Client(timeout=30, headers={"Authorization": f"Bearer {token}"}) as client:
        added = collect(args.api, HERE / "images", HERE / "cases.csv", client)
    print(f"Added {added} screenshot(s). Now fill in true_type, must_words and true_brand "
          f"in {HERE / 'cases.csv'}.")


if __name__ == "__main__":
    main()
