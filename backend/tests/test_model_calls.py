"""The model call log: what each kind of call records, what is never recorded, the summary."""

import json
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx2
import pytest

from app import model_calls
from app.config import settings
from app.vision import VisionError, identify
from tests.test_vision import GOOD, groq_reply

OK = groq_reply(json.dumps(GOOD))


@pytest.fixture
def log_file(tmp_path):
    """Real logging to a temporary file, taken down again after the test."""
    path = tmp_path / "data" / "calls.jsonl"
    model_calls.logger.handlers.clear()
    model_calls.start_logging(path)
    yield path
    for handler in model_calls.logger.handlers:
        handler.close()
    model_calls.logger.handlers.clear()
    model_calls.logger.setLevel(logging.NOTSET)


def lines(path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def ask(*replies):
    """identify() against a fake Groq that gives these replies (or raises them) in order."""
    queue = list(replies)

    def handler(request):
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    return identify(b"secret-jpeg-bytes", httpx2.Client(transport=httpx2.MockTransport(handler)))


def test_a_good_call_is_logged(log_file):
    ask(OK)
    [call] = lines(log_file)
    assert (call["result"], call["http_status"], call["attempt"]) == ("ok", 200, 1)
    assert call["model"] == settings.groq_model
    assert call["latency_ms"] >= 0 and call["request_id"]


@pytest.mark.parametrize("reply, result, http_status", [
    (httpx2.ReadTimeout("slow"), "timeout", None),
    (httpx2.ConnectError("down"), "network", None),
    (httpx2.Response(503), "server_error", 503),
    (groq_reply("not json"), "bad_output", 200),
])
def test_a_retry_shares_the_request_id(log_file, reply, result, http_status):
    ask(reply, OK)
    first, second = lines(log_file)
    assert (first["result"], first["http_status"], first["attempt"]) == (result, http_status, 1)
    assert (second["result"], second["attempt"]) == ("ok", 2)
    assert first["request_id"] == second["request_id"]


@pytest.mark.parametrize("status, result", [(429, "rate_limited"), (401, "rejected")])
def test_failures_that_are_not_retried(log_file, status, result):
    with pytest.raises(VisionError):
        ask(httpx2.Response(status))
    [call] = lines(log_file)
    assert (call["result"], call["http_status"]) == (result, status)


def test_latency_is_the_time_of_that_call(log_file, monkeypatch):
    clock = iter([10.0, 11.5, 20.0, 20.25])
    fake_time = SimpleNamespace(perf_counter=lambda: next(clock))
    monkeypatch.setattr("app.vision.time", fake_time)
    monkeypatch.setattr("app.model_calls.time", fake_time)
    ask(httpx2.Response(503), OK)
    assert [c["latency_ms"] for c in lines(log_file)] == [1500, 250]


def test_only_these_fields_are_logged(log_file):
    ask(OK)
    ask(groq_reply("private model text"), OK)
    allowed = {"time", "request_id", "attempt", "model", "result", "http_status", "latency_ms"}
    assert all(set(call) == allowed for call in lines(log_file))
    text = log_file.read_text()
    for private in ("secret-jpeg", "c2VjcmV0", "private model text", "velvet",
                    settings.groq_api_key.get_secret_value()):
        assert private not in text


def call(request_id, result="ok", ms=1000, attempt=1, age_days=0.0):
    return {"time": (datetime.now(UTC) - timedelta(days=age_days)).isoformat(), "request_id": request_id,
            "attempt": attempt, "result": result, "latency_ms": ms}


def test_summary():
    text = model_calls.summary([
        call("a", ms=1000), call("b", ms=2000), call("c", ms=6000),
        call("d", "bad_output", ms=9000), call("d", ms=3000, attempt=2),
        call("e", "rate_limited", ms=100),
    ])
    assert "5, 4 answered (80%)" in text
    assert "6, 4 ok, 2 failed" in text
    assert "1, 1 worked" in text
    assert "median 2.5 s, 95% within 6.0 s, slowest 6.0 s" in text  # failed calls left out
    assert "bad_output 1, rate_limited 1" in text


def test_summary_with_nothing_or_only_failures():
    assert model_calls.summary([]) == "No model calls."
    assert "0 answered (0%)" in model_calls.summary([call("a", "timeout")])


def test_command_reads_old_files_and_skips_old_calls_and_broken_lines(tmp_path, monkeypatch, capsys):
    path = tmp_path / "calls.jsonl"
    path.write_text(json.dumps(call("new")) + '\n{"time": "2026-1')
    path.with_name("calls.jsonl.1").write_text(
        json.dumps(call("ancient", age_days=30)) + "\n" + json.dumps(call("recent", age_days=2)) + "\n")
    monkeypatch.setattr(settings, "model_call_log", str(path))
    model_calls.main([])
    assert "Requests   2, 2 answered" in capsys.readouterr().out
    model_calls.main(["--days", "1"])
    assert "Requests   1, 1 answered" in capsys.readouterr().out
