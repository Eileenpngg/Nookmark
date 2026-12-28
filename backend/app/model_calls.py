"""A log of every vision model call: how long it took, and whether and why it failed.

    docker compose exec backend python -m app.model_calls            # the last 7 days
    docker compose exec backend python -m app.model_calls --days 1

One JSON line per call to Groq, in settings.model_call_log and in the server's own output.
A retry is a second line with the same request_id. Never logged: the screenshot, the model's
answer, the user, or the API key. Answers from our cache aren't model calls.
"""

import argparse
import json
import logging
import math
import statistics
import time
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Literal

from app.config import settings

logger = logging.getLogger("app.model_calls")
MAX_FILE_BYTES = 1_000_000  # about 5,000 calls; then a new file is started
OLD_FILES = 2

Result = Literal[
    "ok",
    "timeout",       # no answer in time
    "network",       # couldn't reach Groq
    "rate_limited",  # 429
    "server_error",  # 5xx
    "rejected",      # any other status: bad key, bad model, bad request
    "bad_output",    # answered, but not in the format we require
]


def record(request_id: str, attempt: int, started: float, result: Result,
           http_status: int | None = None) -> None:
    """started: time.perf_counter() just before the call."""
    logger.info(json.dumps({
        "time": datetime.now(UTC).isoformat(timespec="milliseconds"),
        "request_id": request_id,
        "attempt": attempt,
        "model": settings.groq_model,
        "result": result,
        "http_status": http_status,
        "latency_ms": round((time.perf_counter() - started) * 1000),
    }))


def start_logging(path: Path | None = None) -> None:
    """Called when the server starts. Scripts that don't call it (accuracy runs) log nothing,
    so the summary shows real use only."""
    if logger.handlers:
        return
    path = path or Path(settings.model_call_log)
    path.parent.mkdir(parents=True, exist_ok=True)
    handlers = [
        RotatingFileHandler(path, maxBytes=MAX_FILE_BYTES, backupCount=OLD_FILES, encoding="utf-8"),
        logging.StreamHandler(),
    ]
    for handler in handlers:
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    logger.setLevel(logging.INFO)


def read_calls(path: Path, since: datetime) -> list[dict]:
    calls = []
    files = [path.with_name(f"{path.name}.{n}") for n in range(OLD_FILES, 0, -1)] + [path]
    for file in files:
        if not file.exists():
            continue
        for line in file.read_text(encoding="utf-8").splitlines():
            try:
                call = json.loads(line)
                if datetime.fromisoformat(call["time"]) >= since:
                    calls.append(call)
            except (ValueError, KeyError, TypeError):
                continue  # a line cut short by a crash
    return calls


def summary(calls: Iterable[dict]) -> str:
    calls = list(calls)
    if not calls:
        return "No model calls."
    failures = Counter(c["result"] for c in calls if c["result"] != "ok")
    ok = [c for c in calls if c["result"] == "ok"]
    requests = {c["request_id"] for c in calls}
    answered = {c["request_id"] for c in ok}
    lines = [
        f"Requests   {len(requests)}, {len(answered)} answered ({len(answered) / len(requests):.0%})",
        f"Calls      {len(calls)}, {len(ok)} ok, {len(calls) - len(ok)} failed",
        f"Retries    {sum(c['attempt'] > 1 for c in calls)}, {sum(c['attempt'] > 1 for c in ok)} worked",
    ]
    if ok:
        times = sorted(c["latency_ms"] / 1000 for c in ok)
        p95 = times[math.ceil(len(times) * 0.95) - 1]
        lines.append(f"Time (ok)  median {statistics.median(times):.1f} s, "
                     f"95% within {p95:.1f} s, slowest {times[-1]:.1f} s")
    if failures:
        lines.append("Failures   " + ", ".join(f"{name} {n}" for name, n in failures.most_common()))
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Summary of the vision model calls.")
    parser.add_argument("--days", type=float, default=7)
    args = parser.parse_args(argv)
    calls = read_calls(Path(settings.model_call_log), datetime.now(UTC) - timedelta(days=args.days))
    print(f"Vision model calls, last {args.days:g} day(s)\n\n{summary(calls)}")


if __name__ == "__main__":
    main()
