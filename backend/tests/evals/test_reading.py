"""The files of the tool, read like any file that comes from outside, and the command lines."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from livingpaper.application.chat_options import QueryMode
from livingpaper.evals.files import EvalError
from livingpaper.evals.judge import JudgePrompt, parse_verdict, read_judge_prompt
from livingpaper.evals.options import parse_charts, parse_compare, parse_latency, parse_run
from livingpaper.evals.prices import read_prices
from livingpaper.evals.questions import ConversationTurn, EvalQuestion, read_questions
from livingpaper.evals.records import (
    EvalResult,
    RunJudge,
    RunModel,
    RunRecord,
    RunTokens,
    TokenUsage,
    load_run,
    new_run_id,
    save_run,
)

QUESTION = {"id": "q-1", "category": "normal", "input": "What did you dream of?", "expectedOutput": " Paris. "}


def write(path: Path, content: Any) -> Path:
    path.write_text(json.dumps(content) if not isinstance(content, str) else content, encoding="utf-8")
    return path


def questions_file(tmp_path: Path, **changes: Any) -> Path:
    content = {
        "schemaVersion": 1,
        "dataset": "bovary",
        "bookId": "madame-bovary",
        "character": "Emma Bovary",
        "items": [QUESTION],
    }
    return write(tmp_path / "questions.json", content | changes)


# ---- Questions ----


def test_a_questions_file_is_read_with_its_follow_ups_and_phrases(tmp_path: Path) -> None:
    follow_up = {
        "id": "q-2",
        "category": "follow-up",
        "input": "And then?",
        "passageQuotes": [" the ball "],
        "conversation": [{"role": "user", "content": "Hello"}, {"role": "assistant", "content": "Bonjour"}],
    }

    questions = read_questions(questions_file(tmp_path, items=[QUESTION, follow_up]))

    assert questions.dataset == "bovary" and questions.character == "Emma Bovary"
    assert questions.items[0].expected_output == "Paris."
    assert questions.items[1].passage_quotes == ("the ball",)
    assert questions.items[1].conversation == (ConversationTurn(False, "Hello"), ConversationTurn(True, "Bonjour"))


@pytest.mark.parametrize(
    ("changes", "named"),
    [
        ({"schemaVersion": 2}, "schemaVersion"),
        ({"bookId": "../x"}, "bookId"),
        ({"items": []}, "items"),
        ({"items": [QUESTION, QUESTION]}, "unique item ids"),
        ({"items": [QUESTION | {"id": "Q 1"}]}, "an item id"),
        ({"items": [QUESTION | {"input": "x" * 4001}]}, "the input of q-1"),
        ({"items": [QUESTION | {"passageQuotes": []}]}, "passageQuotes of q-1"),
        ({"items": [QUESTION | {"conversation": [{"role": "user", "content": "Hi"}]}]}, "conversation of q-1"),
        (
            {"items": [QUESTION | {"conversation": [{"role": "assistant", "content": "a"}, {"role": "user", "content": "b"}]}]},
            "conversation",
        ),
    ],
)
def test_a_questions_file_that_cannot_be_used_says_what_is_wrong(tmp_path: Path, changes: dict[str, Any], named: str) -> None:
    with pytest.raises(EvalError, match=named):
        read_questions(questions_file(tmp_path, **changes))


def test_a_questions_file_that_is_not_json_or_too_large_is_refused(tmp_path: Path) -> None:
    with pytest.raises(EvalError, match="not valid JSON"):
        read_questions(write(tmp_path / "q.json", "{"))
    with pytest.raises(EvalError, match="too large"):
        read_questions(write(tmp_path / "q.json", " " * 1_048_577))
    with pytest.raises(EvalError, match="does not exist"):
        read_questions(tmp_path / "none.json")


def test_the_questions_of_the_repository_are_valid() -> None:
    evals = Path(__file__).resolve().parents[3] / "evals"
    for path in [
        *evals.glob("*/questions.json"),
        *evals.glob("bovary/*.json"),
        *evals.glob("cyrano/*.json"),
        *evals.glob("alice/*.json"),
    ]:
        assert read_questions(path).items


# ---- The judge ----


def test_a_judge_prompt_needs_its_variables_and_renders_in_one_pass(tmp_path: Path) -> None:
    template = "{characterName} of {bookTitle}. Q: {question} R: {reply} E: {expectedAnswer}"
    prompt = read_judge_prompt(
        write(tmp_path / "j.json", {"schemaVersion": 1, "version": "2", "scoreName": "s", "template": template})
    )

    assert prompt.needs_expected_answer
    assert (
        prompt.render("Emma", "Bovary", "Why?", "I wrote {question}", "Paris")
        == "Emma of Bovary. Q: Why? R: I wrote {question} E: Paris"
    )
    with pytest.raises(EvalError, match=r"\{reply\}"):
        read_judge_prompt(
            write(tmp_path / "j.json", {"schemaVersion": 1, "version": "2", "scoreName": "s", "template": "{question}"})
        )


def test_a_follow_up_is_given_to_the_judge_with_what_was_said_before() -> None:
    question = EvalQuestion("q", "c", "And then?", "", None, (ConversationTurn(False, "Hi"), ConversationTurn(True, "Bonjour")))

    rendered = JudgePrompt("1", "s", "{question}").render_question("Emma", "Bovary", question, "reply")

    assert rendered == "Earlier in the conversation:\nUser: Hi\nEmma: Bonjour\n\nNow the user asks:\nAnd then?"


@pytest.mark.parametrize(
    ("text", "score"),
    [
        ('```json\n{"score": 4, "reason": " Good. "}\n```', 4),
        ('Here: {"score": 5.0}', 5),
        ('{"score": 4.5}', None),
        ('{"score": 6}', None),
        ('{"score": "4"}', None),
        ('{"score": true}', None),
        ("no grade", None),
        ("", None),
    ],
)
def test_a_verdict_is_a_whole_grade_from_1_to_5_or_nothing(text: str, score: int | None) -> None:
    verdict = parse_verdict(text)

    assert (verdict.score if verdict else None) == score


def test_the_reason_of_a_verdict_is_cut_short() -> None:
    verdict = parse_verdict(json.dumps({"score": 3, "reason": "a" * 600}))

    assert verdict is not None and len(verdict.reason) == 500


# ---- Prices ----


def test_a_price_is_per_million_tokens_with_the_cached_ones_at_their_own_price(tmp_path: Path) -> None:
    content = {
        "schemaVersion": 1,
        "currency": "USD",
        "models": {"m": {"input": 1.0, "cachedInput": 0.1, "output": 2.0, "name": "Model M"}, "local": {"input": 0, "output": 0}},
    }
    prices = read_prices(write(tmp_path / "p.json", content))

    assert prices.cost_of("m", TokenUsage(1_000_000, 500_000, 1_000_000)) == pytest.approx(0.5 + 0.05 + 2.0)
    assert prices.cost_of("local", TokenUsage(10, 0, 10)) == 0
    assert prices.cost_of("unknown", TokenUsage(1, 0, 1)) is None
    assert prices.name_of("m") == "Model M" and prices.name_of("local") == "local"
    with pytest.raises(EvalError, match="not negative"):
        read_prices(write(tmp_path / "p.json", content | {"models": {"m": {"input": -1, "output": 0}}}))


# ---- Runs ----


def record(run_id: str = "20261201-120000-gpt") -> RunRecord:
    return RunRecord(
        run_id,
        datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
        datetime(2026, 12, 1, 12, 5, tzinfo=UTC),
        "bovary",
        "madame-bovary",
        "Emma Bovary",
        1,
        RunModel("OpenRouter", "openai/gpt"),
        RunJudge("OpenRouter", "judge", "2", "character-fidelity"),
        RunTokens(TokenUsage(10, 2, 3), TokenUsage(4, 0, 1)),
        [EvalResult("q", "normal", 1, 5, "Good.", None, "Question ?", "Réponse « en français »")],
        label="rule",
        prompts_hash="0123456789ab",
    )


def test_a_run_is_saved_with_the_accents_as_they_are_and_never_over_another(tmp_path: Path) -> None:
    first = save_run(tmp_path, record())
    second = save_run(tmp_path, record())

    assert first.name == "20261201-120000-gpt.json" and second.name == "20261201-120000-gpt-2.json"
    assert "« en français »" in first.read_text(encoding="utf-8")
    assert load_run(second) == record()


def test_the_id_of_a_run_is_its_time_and_a_slug_of_the_model() -> None:
    assert new_run_id(datetime(2026, 11, 23, 19, 13, 24, tzinfo=UTC), "Qwen/Qwen3:32B") == "20261123-191324-qwen-qwen3-32b"
    assert new_run_id(datetime(2026, 11, 23, tzinfo=UTC), "///") == "20261123-000000-model"


def test_a_run_file_with_a_part_left_out_is_named_incomplete(tmp_path: Path) -> None:
    with pytest.raises(EvalError, match="incomplete"):
        load_run(write(tmp_path / "r.json", {"schemaVersion": 1, "id": "r"}))
    with pytest.raises(EvalError, match="schemaVersion"):
        load_run(write(tmp_path / "r.json", {"schemaVersion": 2}))


# ---- Command lines ----


def environment(values: dict[str, str]) -> Any:
    return values.get


def test_the_run_options_are_read_with_the_models_from_the_variables() -> None:
    options = parse_run(
        ["run", "--repeats", "2", "--label", " rule ", "--local-only", "--max-tokens", "500"],
        environment({"EVAL_CHAT_PROVIDER": " gpt ", "EVAL_JUDGE_PROVIDER": ""}),
    )

    assert (options.repeats, options.label, options.local_only, options.max_output_tokens) == (2, "rule", True, 500)
    assert options.chat_provider == "gpt" and options.judge_provider is None
    assert parse_run([], environment({})).show_help and parse_run(["run", "-h"], environment({})).show_help


def test_the_search_options_are_read_together() -> None:
    options = parse_run(
        ["run", "--book-data", "data", "--embedding", "bge-m3", "--query-mode", "TOOL", "--passages", "6"], environment({})
    )

    assert options.retrieval is not None
    assert (options.retrieval.mode, options.retrieval.passages, options.retrieval.embedding_url) == (QueryMode.TOOL, 6, None)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["walk"], "Unknown command"),
        (["run", "--colour", "x"], "Unknown option"),
        (["run", "--chat"], "needs a value"),
        (["run", "--chat", "a", "--chat", "b"], "given twice"),
        (["run", "--repeats", "21"], "--repeats"),
        (["run", "--label", "x" * 61], "--label"),
        (["run", "--max-tokens", "0"], "--max-tokens"),
        (["run", "--passages", "3"], "needs --embedding"),
        (["run", "--embedding", "bge-m3"], "needs --book-data"),
        (["run", "--embedding", "e", "--book-data", "d", "--embedding-url", "ftp://x"], "--embedding-url"),
        (["run", "--embedding", "e", "--book-data", "d", "--query-mode", "guess"], "--query-mode"),
        (["run", "--embedding", "e", "--book-data", "d", "--passages", "11"], "--passages"),
    ],
)
def test_a_wrong_run_option_says_what_is_wrong(args: list[str], message: str) -> None:
    with pytest.raises(EvalError, match=message):
        parse_run(args, environment({}))


def test_compare_latency_and_charts_read_their_arguments() -> None:
    compare = parse_compare(["compare", "a", "--prices", "p.json", "b"])
    assert (compare.run_a, compare.run_b, compare.prices_path) == ("a", "b", "p.json")
    assert parse_compare(["compare"]).show_help
    with pytest.raises(EvalError, match="exactly two runs"):
        parse_compare(["compare", "a", "b", "c"])

    latency = parse_latency(["latency", "a", "b", "--out", "l.json"])
    assert (latency.runs, latency.out_path) == (("a", "b"), "l.json")
    with pytest.raises(EvalError, match="at least one run"):
        parse_latency(["latency", "--out", "l.json"])

    assert parse_charts(["charts", "--out", "folder"]).out_folder == "folder"
    with pytest.raises(EvalError, match="Unknown argument"):
        parse_charts(["charts", "extra"])
