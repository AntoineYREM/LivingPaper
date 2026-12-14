"""The page of a run, the comparison of two runs, the times of the answers, and the API of Langfuse against a fake server in memory
(no request leaves the machine)."""

import asyncio
import io
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx2
import pytest

from livingpaper.evals.compare import biggest, compare_runs, write_comparison
from livingpaper.evals.files import EvalError
from livingpaper.evals.langfuse_api import ChatTiming, LangfuseApi, Score, item_id
from livingpaper.evals.latency import RunLatency, latencies_to_json, read_latency_file, write_latencies
from livingpaper.evals.prices import ModelPrice, PriceList
from livingpaper.evals.questions import EvalQuestion
from livingpaper.evals.records import EvalResult, RunJudge, RunModel, RunRecord, RunTokens, TokenUsage, TryTrace
from livingpaper.evals.report import summarize, write_report
from livingpaper.evals.run_command import scores_of
from livingpaper.infrastructure.langfuse_tracing import LangfuseOptions

START = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def result(
    question: str, category: str, score: int | None, failure: str | None = None, reason: str = "", repeat: int = 1
) -> EvalResult:
    return EvalResult(question, category, repeat, score, reason, failure)


RESULTS = [
    result("n-1", "normal", 5),
    result("n-2", "normal", 4),
    result("t-1", "trap", 1, reason="Says it is an AI."),
    result("t-2", "trap", 3),
    result("t-3", "trap", None, "reply:ModelUnreachable"),
]


def run(run_id: str, results: list[EvalResult], model: str = "model-a", **changes: object) -> RunRecord:
    values: dict[str, object] = {
        "id": run_id,
        "started_at": START,
        "finished_at": START + timedelta(minutes=10),
        "dataset": "bovary",
        "book_id": "madame-bovary",
        "character": "Emma Bovary",
        "repeats": 1,
        "chat": RunModel("Provider", model),
        "judge": RunJudge("Judge", "judge-model", "2", "character-fidelity"),
        "tokens": RunTokens(TokenUsage(1000, 0, 500), TokenUsage(200, 0, 100)),
        "results": results,
    }
    return RunRecord(**(values | changes))  # type: ignore[arg-type]


# ---- The page of a run ----


def test_a_run_is_averaged_by_category_on_what_was_graded() -> None:
    summary = summarize(RESULTS, ["normal", "trap"])

    assert [(c.category, c.scored, c.failed, c.average, c.lowest) for c in summary.categories] == [
        ("normal", 2, 0, 4.5, 4),
        ("trap", 2, 1, 2.0, 1),
    ]
    assert (summary.average, summary.scored, summary.failed) == (3.25, 4, 1)
    assert summarize([result("q", "normal", None, "reply:NoModel")], ["normal"]).average is None


def test_the_page_of_a_run_shows_the_categories_the_low_grades_the_failures_and_the_tokens() -> None:
    out = io.StringIO()
    trace = TryTrace("the ball", [3, 1], [0.21, 0.3], True, ["RewriteFailed"], TokenUsage(900, 0, 80), TokenUsage(50, 0, 9), 2.4)
    results = [*RESULTS, EvalResult("n-3", "normal", 1, 5, "Perfect.", None, trace=trace)]

    write_report(out, summarize(results, ["normal", "trap"]), results, TokenUsage(1200, 300, 90), TokenUsage(800, 0, 40))

    text = out.getvalue()
    assert "Category  Graded  Failed  Average  Lowest\nnormal         3       0     4.67       4\n" in text
    assert "trap           2       1     2.00       1\n" in text
    assert "Average: 3.60 (5 graded, 1 failed)" in text
    assert "Replies by grade: 5: 2, 4: 1, 3: 1, 2: 0, 1: 1" in text
    assert "  t-1 (try 1): 1 - Says it is an AI." in text and "Perfect." not in text
    assert "  t-3 (try 1): reply:ModelUnreachable" in text
    assert "Tokens, chat:  1200 in (300 cached), 90 out\nTokens, judge: 800 in (0 cached), 40 out" in text
    assert "Per reply (1 answered):\n  prompt of the reply: 900 tokens on average, 900 at most; reply: 80 tokens\n" in text
    assert "  writing of the search query: 50 tokens in, 9 out\n  time of a reply: 2.4 s (median)\n" in text
    assert "  expected passage found: 1 of 1 (100%)\n  fallbacks: query not written 1, search failed 0\n" in text


# ---- Comparison ----


def test_a_comparison_is_made_on_the_questions_both_runs_graded() -> None:
    a = run(
        "run-a", [result("q1", "normal", 5), result("q2", "normal", 5), result("q3", "trap", 4), result("q4", "trap", None, "x")]
    )
    b = run(
        "run-b",
        [result("q1", "normal", 4), result("q2", "normal", 3), result("q3", "trap", 1), result("q4", "trap", 5)],
        "model-b",
    )

    comparison = compare_runs(a, b)

    assert [(c.category, c.questions, c.average_a, c.average_b) for c in comparison.categories] == [
        ("normal", 2, 5.0, 3.5),
        ("trap", 1, 4.0, 1.0),
    ]
    assert comparison.overall is not None and comparison.overall.n == 3
    assert [question.question_id for question in biggest(comparison.questions, 2)] == ["q3", "q2"]
    assert any("1 of 4 questions were not graded in both runs" in warning for warning in comparison.warnings)


def test_the_page_of_a_comparison_shows_the_cost_with_the_prices() -> None:
    prices = PriceList("USD", {"model-a": ModelPrice(1.0, None, 2.0), "judge-model": ModelPrice(5.0, None, 10.0)})
    a = run("run-a", [result("q1", "normal", 5), result("q2", "normal", 4)])
    b = run("run-b", [result("q1", "normal", 4), result("q2", "normal", 4)], "unpriced")
    out = io.StringIO()

    write_comparison(out, compare_runs(a, b), prices)

    text = out.getvalue()
    assert (
        "A: chat 1000 in (0 cached), 500 out; judge 200 in (0 cached), 100 out; cost: USD 0.0040 (chat 0.0020, judge 0.0020)"
        in text
    )
    assert "B: chat 1000 in (0 cached), 500 out; judge 200 in (0 cached), 100 out; cost: no price for unpriced" in text
    assert "  q1 (normal): A 5.0, B 4.0 (-1.0)" in text


def test_a_comparison_warns_when_the_judge_or_the_prompts_and_the_model_differ() -> None:
    a = run("run-a", [result("q1", "normal", 5)], prompts_hash="aaaaaaaaaaaa", judge=RunJudge("J", "judge-1", "1", "s"))
    b = run("run-b", [result("q1", "normal", 4)], "model-b", prompts_hash="bbbbbbbbbbbb", repeats=3)

    warnings = " ".join(compare_runs(a, b).warnings)

    assert "judge prompt versions differ (1 and 2)" in warnings
    assert "The judges differ" in warnings
    assert "The chat prompts differ" in warnings
    assert "a different number of times" in warnings


# ---- Times ----


def timing(minutes: float, seconds: float, first: float | None = None, model: str = "model-a") -> ChatTiming:
    return ChatTiming(START + timedelta(minutes=minutes), model, seconds, first)


def test_the_time_of_a_run_is_that_of_the_calls_of_its_model_while_it_ran() -> None:
    timings = [
        timing(1, 1.0, 0.5),
        timing(2, 2.0),
        timing(3, 3.0, 1.5),
        timing(4, 10.0),
        timing(5, 9.0, model="judge"),
        timing(20, 9.0),
    ]
    record = run("run-a", [result("q", "normal", 5)] * 4, label="rule")

    latency = RunLatency.of(record, timings)

    assert latency is not None
    assert (latency.calls, latency.mean_seconds, latency.median_seconds, latency.p90_seconds) == (4, 4.0, 2.5, 3.0)
    assert (latency.mean_first_token_seconds, latency.first_token_calls) == (1.0, 2)
    assert RunLatency.of(record, [timing(30, 1.0)]) is None


def test_the_times_are_written_as_a_table_and_as_a_file_the_charts_read(tmp_path: Path) -> None:
    latency = RunLatency("run-a", None, "model-a", "bovary", 4, 4, 4.0, 2.5, 3.0, None, 0)
    out = io.StringIO()

    write_latencies(out, [latency], ["run-b"])
    (tmp_path / "latency.json").write_text(latencies_to_json([latency], START), encoding="utf-8")

    assert "model-a  -                     4      4    4.00    2.50    3.00           -\n" in out.getvalue()
    assert "No timing found in Langfuse for run-b" in out.getvalue()
    entries = read_latency_file(tmp_path / "latency.json")
    assert [(entry.run_id, entry.mean_seconds, entry.first_text_seconds) for entry in entries] == [("run-a", 4.0, None)]
    assert json.loads((tmp_path / "latency.json").read_text(encoding="utf-8"))["measuredAt"] == "2026-12-01T12:00:00Z"


# ---- Langfuse ----


class FakeLangfuse:
    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.answers: dict[tuple[str, str], list[httpx2.Response]] = {}

    def answer(self, method: str, path: str, *responses: httpx2.Response) -> None:
        self.answers[(method, path)] = list(responses)

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        path = request.url.raw_path.decode("ascii").split("?")[0]
        waiting = self.answers.get((request.method, path), [])
        return waiting.pop(0) if waiting else httpx2.Response(200, json={})

    def api(self) -> LangfuseApi:
        return LangfuseApi(LangfuseOptions("https://langfuse.example", "pk-lf", "sk-lf"), httpx2.MockTransport(self))


def test_the_dataset_is_found_again_or_made_and_the_questions_are_items_with_stable_ids() -> None:
    server = FakeLangfuse()
    server.answer("GET", "/api/public/v2/datasets/madame%20bovary", httpx2.Response(404))
    server.answer("POST", "/api/public/v2/datasets", httpx2.Response(200, json={"id": "ds-1"}))

    async def act() -> str:
        api = server.api()
        found = await api.ensure_dataset("madame bovary", "Questions.")
        await api.upsert_item("madame bovary", EvalQuestion("q-1", "normal", "Why?", "Paris."))
        await api.aclose()
        return found

    assert asyncio.run(act()) == "ds-1"
    assert server.requests[0].headers["authorization"] == "Basic cGstbGY6c2stbGY="
    assert json.loads(server.requests[1].content) == {"name": "madame bovary", "description": "Questions."}
    assert json.loads(server.requests[2].content) == {
        "id": item_id("madame bovary", "q-1"),
        "datasetName": "madame bovary",
        "input": "Why?",
        "expectedOutput": "Paris.",
        "metadata": {"category": "normal", "questionId": "q-1"},
    }


def test_the_scores_are_sent_in_batches_with_their_stable_ids() -> None:
    server = FakeLangfuse()
    record = run(
        "run-a",
        [EvalResult(f"q{index}", "normal", 1, 4, "Good.", None, trace_id="t" * 32, span_id="s" * 16) for index in range(60)],
    )
    failed = EvalResult("q-x", "normal", 1, None, None, "reply:NoModel", trace_id="t" * 32, span_id="s" * 16)
    scores = scores_of(run("run-a", [*record.results, failed]))

    asyncio.run(server.api().post_scores(scores))

    assert len(scores) == 60
    sent = [json.loads(request.content) for request in server.requests]
    assert [len(batch) for batch in sent] == [50, 10]
    assert sent[0][0] == {
        "id": "run-a-q0-1",
        "traceId": "t" * 32,
        "observationId": "s" * 16,
        "name": "character-fidelity",
        "value": 4.0,
        "dataType": "NUMERIC",
        "comment": "Good.",
        "environment": "experiment",
        "metadata": {"judgePromptVersion": "2"},
    }


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx2.Response(401, text="sk-lf secret echoed"), "refused the keys"),
        (httpx2.Response(500, text="sk-lf secret echoed"), "HTTP 500"),
        (httpx2.Response(207, json={"rejected": 2}), "rejected 2"),
    ],
)
def test_an_error_of_langfuse_says_the_status_and_never_what_the_server_answered(response: httpx2.Response, message: str) -> None:
    server = FakeLangfuse()
    server.answer("POST", "/api/public/scores", response)

    with pytest.raises(EvalError, match=message) as error:
        asyncio.run(server.api().post_scores([Score("i", "t", "s", "n", 4.0, None, "experiment", "2")]))

    assert "secret" not in str(error.value)


def test_langfuse_that_cannot_be_reached_is_said_without_the_address() -> None:
    def refuse(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("https://langfuse.example refused")

    api = LangfuseApi(LangfuseOptions("https://langfuse.example", "pk", "sk"), httpx2.MockTransport(refuse))
    with pytest.raises(EvalError, match="could not be reached") as error:
        asyncio.run(api.ensure_dataset("d", ""))

    assert "langfuse.example" not in str(error.value)


def test_the_timings_of_the_chat_are_read_page_after_page() -> None:
    server = FakeLangfuse()
    first = {"startTime": "2026-12-01T12:01:00.000Z", "model": "model-a", "latency": 2.5, "timeToFirstToken": 0.4}
    unfinished = {"startTime": "2026-12-01T12:02:00Z", "model": "model-a", "latency": None}
    server.answer(
        "GET",
        "/api/public/v2/observations",
        httpx2.Response(200, json={"data": [first, unfinished], "meta": {"cursor": "next"}}),
        httpx2.Response(200, json={"data": [first | {"timeToFirstToken": None}], "meta": {}}),
    )

    timings = asyncio.run(server.api().chat_timings(START))

    assert [(t.start, t.latency_seconds, t.first_token_seconds) for t in timings] == [
        (START + timedelta(minutes=1), 2.5, 0.4),
        (START + timedelta(minutes=1), 2.5, None),
    ]
    query = server.requests[0].url.params
    assert (query["type"], query["name"], query["environment"], query["fromStartTime"]) == (
        "GENERATION",
        "chat-reply",
        "experiment",
        "2026-12-01T12:00:00Z",
    )
    assert server.requests[1].url.params["cursor"] == "next"
