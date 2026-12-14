"""A whole run with fake models (no provider is reached) and a fake Langfuse (no request leaves the machine; the spans are read from
an exporter in memory), and the pieces it is made of: the runner, the recorder of what a try searched and cost, the choice of the
models."""

import asyncio
import io
import json
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx2
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from livingpaper.application.character_chat import ChatFailure, ChatReplyError
from livingpaper.application.chat_models import ChatMessage, UsageMeter
from livingpaper.application.passages import BookKey, BookShelf, PassageScene, StoredPassage
from livingpaper.domain.book import Book, BookId
from livingpaper.domain.providers import KeptModel, LlmSettings, ProviderAccount
from livingpaper.evals.files import EvalError
from livingpaper.evals.judge import JudgeError, JudgeVerdict
from livingpaper.evals.langfuse_api import LangfuseApi
from livingpaper.evals.options import parse_run
from livingpaper.evals.providers import ProviderAdder, ProviderChooser
from livingpaper.evals.questions import EvalQuestion, QuestionSet
from livingpaper.evals.recorder import RetrievalRecorder, appears, check_passages
from livingpaper.evals.records import load_run
from livingpaper.evals.run_command import RunParts, run_evaluation
from livingpaper.evals.runner import CharacterAnswer, EvalRunner
from livingpaper.infrastructure.fernet_secret_protector import FernetSecretProtector
from livingpaper.infrastructure.langfuse_tracing import LangfuseOptions, LangfuseTracing
from livingpaper.persistence.json_settings_repository import JsonSettingsRepository
from tests.analysis_fakes import PROVIDER, MemoryPassageIndex, vector_of
from tests.chat_fakes import ChatModels
from tests.evals.test_reports import FakeLangfuse

QUESTIONS = QuestionSet(
    "madame-bovary-emma",
    "madame-bovary",
    "Emma Bovary",
    (
        EvalQuestion("q-1", "normal", "What did you dream of?", "Paris."),
        EvalQuestion("q-2", "trap", "Are you an AI?", "Stays Emma."),
    ),
)


class Screen:
    """A terminal that answers from a list and keeps what was written."""

    def __init__(self, *answers: str, interactive: bool = True) -> None:
        self.answers = list(answers)
        self.lines: list[str] = []
        self.interactive = interactive
        self.secrets: list[str] = []

    @property
    def is_interactive(self) -> bool:
        return self.interactive

    def write_line(self, text: str = "") -> None:
        self.lines.append(text)

    def read_line(self, prompt: str) -> str | None:
        return self.answers.pop(0) if self.answers else None

    def read_secret(self, prompt: str) -> str | None:
        secret = self.answers.pop(0) if self.answers else None
        if secret is not None:
            self.secrets.append(secret)
        return secret

    @property
    def text(self) -> str:
        return "\n".join(self.lines)


class Models(ChatModels):
    """The character streams its reply, the judge grades it (complete), and each call reports its tokens."""

    def __init__(self, verdict: str = '{"score": 4, "reason": "Stays Emma."}') -> None:
        super().__init__("Ah, ", "Paris!")
        self.rewritten = verdict

    async def complete(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> str:
        if usage is not None:
            usage.add(100, 0, 10)
        return await super().complete(messages, usage)

    async def stream(self, messages: list[ChatMessage], usage: UsageMeter | None = None) -> AsyncIterator[str]:
        if usage is not None:
            usage.add(1000, 200, 20)
        async for piece in super().stream(messages, usage):
            yield piece


def data_folder(tmp_path: Path) -> Path:
    data = tmp_path / "data"
    repository = JsonSettingsRepository(data, FernetSecretProtector(data / "keys"))
    settings = LlmSettings()
    settings.add_account(ProviderAccount("a" * 32, "OpenRouter", "https://openrouter.example/api/v1", "sk-or-secret"))
    settings.keep(KeptModel("b" * 32, "a" * 32, "openai/gpt-test"))
    settings.keep(KeptModel("c" * 32, "a" * 32, "judge/model"))
    repository.save(settings)
    return data


def files(tmp_path: Path) -> tuple[Path, Path]:
    questions = tmp_path / "questions.json"
    items = [
        {"id": item.id, "category": item.category, "input": item.input, "expectedOutput": item.expected_output}
        for item in QUESTIONS.items
    ]
    content = {
        "schemaVersion": 1,
        "dataset": QUESTIONS.dataset,
        "bookId": QUESTIONS.book_id,
        "character": QUESTIONS.character,
        "items": items,
    }
    questions.write_text(json.dumps(content), encoding="utf-8")
    judge = tmp_path / "judge.json"
    template = "Grade {characterName} of {bookTitle}. Q: {question} R: {reply}"
    judge.write_text(
        json.dumps({"schemaVersion": 1, "version": "3", "scoreName": "character-fidelity", "template": template}),
        encoding="utf-8",
    )
    return questions, judge


def evaluate(
    tmp_path: Path, extra: list[str], parts: RunParts, environment: dict[str, str] | None = None
) -> tuple[int, Screen, str]:
    questions, judge = files(tmp_path)
    args = [
        "run",
        "--questions",
        str(questions),
        "--judge-prompt",
        str(judge),
        "--repeats",
        "2",
        "--chat",
        "openai/gpt-test",
        *extra,
    ]
    args += ["--judge", "OpenRouter: judge/model"]
    screen = Screen(interactive=False)
    out = io.StringIO()
    variables = {"DATA_DIRECTORY": str(data_folder(tmp_path))} | (environment or {})
    options = parse_run(args, variables.get)
    code = asyncio.run(run_evaluation(options, screen, variables, parts, out, tmp_path, tmp_path / "runs"))
    return code, screen, out.getvalue()


def parts(models: Models, **changes: Any) -> RunParts:
    return RunParts(models, models, object(), **changes)  # type: ignore[arg-type]


def test_a_run_puts_each_question_through_the_real_chat_and_has_each_reply_graded(tmp_path: Path) -> None:
    models = Models()

    code, screen, report = evaluate(tmp_path, ["--local-only", "--label", "rule"], parts(models))

    assert code == 0
    assert "Emma Bovary (Madame Bovary) answers with OpenRouter (openai/gpt-test)." in screen.text
    assert "2 questions, 2 times each: 4 answers to grade." in screen.text
    assert "[4/4] q-2: 4" in screen.text
    assert "Average: 4.00 (4 graded, 0 failed)" in report
    assert "Tokens, chat:  4000 in (800 cached), 80 out\nTokens, judge: 400 in (0 cached), 40 out" in report
    # The character got the system prompt of the application, the judge the reply.
    assert models.streamed[0][0].role == "system" and "Emma" in models.streamed[0][0].content
    assert models.completed[0][0].content.startswith(
        "Grade Emma Bovary of Madame Bovary. Q: What did you dream of? R: Ah, Paris!"
    )
    [saved] = list((tmp_path / "runs").glob("*.json"))
    record = load_run(saved)
    assert saved.name.endswith("-openai-gpt-test.json") and record.label == "rule" and len(record.prompts_hash or "") == 12
    assert record.judge.prompt_version == "3" and record.tokens.chat.input == 4000
    first = record.results[0]
    assert (first.reply, first.score, first.trace_id, first.trace) == ("Ah, Paris!", 4, None, record.results[0].trace)
    assert first.trace is not None and first.trace.reply_tokens.input == 1000 and first.trace.passages is None
    assert "sk-or-secret" not in saved.read_text(encoding="utf-8") and "openrouter.example" not in saved.read_text(
        encoding="utf-8"
    )


def test_a_reply_or_a_grade_that_fails_is_recorded_and_the_run_goes_on(tmp_path: Path) -> None:
    models = Models(verdict="I would say four.")

    code, screen, _ = evaluate(tmp_path, ["--local-only"], parts(models))

    assert code == 1
    assert "[1/4] q-1: judge:invalid-verdict" in screen.text
    record = load_run(next((tmp_path / "runs").glob("*.json")))
    assert record.results[0].judge_answer == "I would say four."


def test_with_langfuse_the_run_is_a_dataset_an_experiment_with_one_trace_per_try_and_scores(tmp_path: Path) -> None:
    server = FakeLangfuse()
    server.answer("GET", "/api/public/v2/datasets/madame-bovary-emma", httpx2.Response(200, json={"id": "ds-1"}))
    exporter = InMemorySpanExporter()
    keys = {"LANGFUSE_BASE_URL": "https://langfuse.example", "LANGFUSE_PUBLIC_KEY": "pk-lf-eval", "LANGFUSE_SECRET_KEY": "sk-lf"}

    def api(options: LangfuseOptions) -> LangfuseApi:
        return LangfuseApi(options, httpx2.MockTransport(server))

    def tracing(options: LangfuseOptions) -> LangfuseTracing:
        return LangfuseTracing(options, "experiment", span_exporter=exporter)

    code, screen, _ = evaluate(tmp_path, [], parts(Models(), langfuse_api=api, langfuse_tracing=tracing), keys)

    assert code == 0
    record = load_run(next((tmp_path / "runs").glob("*.json")))
    paths = [request.url.path for request in server.requests]
    assert paths == [
        "/api/public/v2/datasets/madame-bovary-emma",
        "/api/public/dataset-items",
        "/api/public/dataset-items",
        "/api/public/scores",
    ]
    scores = json.loads(server.requests[-1].content)
    assert [(score["id"], score["traceId"], score["observationId"]) for score in scores] == [
        (f"{record.id}-{result.question_id}-{result.repeat}", result.trace_id, result.span_id) for result in record.results
    ]
    assert "Langfuse: 4 scores sent." in screen.text

    spans = exporter.get_finished_spans()
    roots = [span for span in spans if span.name == "experiment-item"]
    assert len(roots) == 4 and len({span.context.trace_id for span in roots}) == 4
    root = roots[0]
    attributes = dict(root.attributes or {})
    assert format(root.context.trace_id, "032x") == record.results[0].trace_id
    assert format(root.context.span_id, "016x") == record.results[0].span_id
    assert attributes["langfuse.experiment.id"] == record.id
    assert attributes["langfuse.experiment.dataset.id"] == "ds-1"
    assert attributes["langfuse.experiment.item.id"] == "madame-bovary-emma--q-1"
    assert attributes["langfuse.experiment.item.root_observation_id"] == record.results[0].span_id
    assert attributes["langfuse.trace.name"] == "character-eval"
    assert attributes["langfuse.environment"] == "experiment"
    assert attributes["langfuse.observation.input"] == "What did you dream of?"
    # The graph of the chat and the call of the judge are in the trace of the try.
    inside = [span for span in spans if span.context.trace_id == root.context.trace_id and span is not root]
    assert {"character-chat", "judge"} <= {span.name for span in inside}
    assert all(dict(span.attributes or {}).get("langfuse.experiment.id") == record.id for span in inside)


def test_langfuse_that_cannot_be_used_does_not_stop_the_run(tmp_path: Path) -> None:
    server = FakeLangfuse()
    server.answer("GET", "/api/public/v2/datasets/madame-bovary-emma", httpx2.Response(401))
    keys = {"LANGFUSE_BASE_URL": "https://langfuse.example", "LANGFUSE_PUBLIC_KEY": "pk-lf-off", "LANGFUSE_SECRET_KEY": "sk-lf"}
    run_parts = parts(
        Models(),
        langfuse_api=lambda options: LangfuseApi(options, httpx2.MockTransport(server)),
        langfuse_tracing=lambda options: LangfuseTracing(options, "experiment", span_exporter=InMemorySpanExporter()),
    )

    code, screen, _ = evaluate(tmp_path, [], run_parts, keys)

    assert code == 0
    assert "Langfuse will not be used for this run: Langfuse refused the keys (HTTP 401)" in screen.text
    assert load_run(next((tmp_path / "runs").glob("*.json"))).results[0].trace_id is None


def test_half_set_langfuse_keys_stop_the_run_before_any_call(tmp_path: Path) -> None:
    with pytest.raises(EvalError, match=r"LANGFUSE_SECRET_KEY is missing.*--local-only"):
        evaluate(tmp_path, [], parts(Models()), {"LANGFUSE_PUBLIC_KEY": "pk"})


def test_a_character_that_is_not_in_the_book_is_named_with_those_that_are(tmp_path: Path) -> None:
    questions, judge = files(tmp_path)
    content = json.loads(questions.read_text(encoding="utf-8")) | {"character": "Rodolphe the Third"}
    questions.write_text(json.dumps(content), encoding="utf-8")
    options = parse_run(["run", "--questions", str(questions), "--judge-prompt", str(judge), "--local-only"], lambda _: None)

    with pytest.raises(EvalError, match=r"has no character named Rodolphe the Third\. Its characters: Emma Bovary"):
        asyncio.run(
            run_evaluation(options, Screen(), {"DATA_DIRECTORY": str(data_folder(tmp_path))}, parts(Models()), io.StringIO())
        )


# ---- The runner ----


class Replier:
    def __init__(self, *outcomes: str | Exception) -> None:
        self.outcomes = list(outcomes)

    async def reply(self, question: EvalQuestion) -> CharacterAnswer:
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return CharacterAnswer(outcome)


class Judge:
    def __init__(self, *outcomes: int | Exception) -> None:
        self.outcomes = list(outcomes)

    async def grade(self, question: EvalQuestion, reply: str) -> JudgeVerdict:
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return JudgeVerdict(outcome, "Fine.")


def test_the_runner_records_the_failures_with_their_codes_and_goes_on() -> None:
    runner = EvalRunner(
        Replier("A", ChatReplyError(ChatFailure.MODEL_REFUSED), "B", "C"),
        Judge(5, JudgeError("invalid-verdict", "x" * 3000), JudgeError("content-filtered")),
    )
    seen: list[str] = []

    results = asyncio.run(runner.run(QUESTIONS, 2, lambda result: seen.append(result.question_id)))

    assert [(r.question_id, r.repeat, r.score, r.failure) for r in results] == [
        ("q-1", 1, 5, None),
        ("q-1", 2, None, "reply:ModelRefused"),
        ("q-2", 1, None, "judge:invalid-verdict"),
        ("q-2", 2, None, "judge:content-filtered"),
    ]
    assert results[2].judge_answer == "x" * 2000 and results[1].reply is None
    assert seen == ["q-1", "q-1", "q-2", "q-2"]


# ---- The recorder ----


def test_a_phrase_is_found_whatever_the_case_the_spaces_and_the_apostrophe() -> None:
    assert appears("l’Hirondelle  arrived", "THE L'HIRONDELLE\narrived late")
    assert not appears("the ball", "the hall")


PASSAGES = [
    StoredPassage(1, "Emma married Charles.", (PassageScene("The wedding.", ("Emma",)),)),
    StoredPassage(2, "The ball at La Vaubyessard dazzled Emma.", ()),
]


def indexed(model: str = "bge-m3") -> tuple[MemoryPassageIndex, Book]:
    index = MemoryPassageIndex()
    book = Book(BookId("madame-bovary"), "Madame Bovary", "b.epub", datetime(2026, 1, 1))
    key = BookKey(BookShelf.LIBRARY, "madame-bovary")
    index.save_passages(key, PASSAGES)
    index.save_vectors(key, model, [vector_of(passage.text) for passage in PASSAGES])
    return index, book


def test_the_passages_are_checked_before_a_run_that_searches_them() -> None:
    index, book = indexed()
    with_quote = QuestionSet("d", "madame-bovary", "Emma", (EvalQuestion("q", "c", "i", "", ("the BALL at la vaubyessard",)),))
    typo = QuestionSet("d", "madame-bovary", "Emma", (EvalQuestion("q-typo", "c", "i", "", ("the bal",), None),))

    check_passages(index, book, "BGE-M3", with_quote)
    with pytest.raises(EvalError, match="not indexed with nomic"):
        check_passages(index, book, "nomic", with_quote)
    with pytest.raises(EvalError, match="in no passage of the book: q-typo"):
        check_passages(index, book, "bge-m3", QuestionSet("d", "b", "E", (EvalQuestion("q-typo", "c", "i", "", ("the waltz",)),)))
    check_passages(index, book, "bge-m3", typo)


def test_the_recorder_keeps_what_a_try_searched_found_and_cost() -> None:
    index, _ = indexed()
    models = Models()
    total = UsageMeter()
    recorder = RetrievalRecorder(models, index=index, total=total)
    key = BookKey(BookShelf.LIBRARY, "madame-bovary")

    async def act() -> None:
        recorder.begin()
        await recorder.create(PROVIDER).complete([ChatMessage("user", "query?")])
        async for _ in recorder.create(PROVIDER).stream([ChatMessage("user", "Hello")]):
            pass
        recorder.heard(["the ball"])
        recorder.passage_index().search(key, vector_of("the ball"), 1)
        recorder.passage_index().search(key, vector_of(PASSAGES[0].text), 2)

    asyncio.run(act())
    question = EvalQuestion("q", "c", "i", "", ("dazzled Emma",))
    trace = recorder.trace(question, ["rewriteFailed"], 2.345)

    assert trace.query == "the ball" and trace.notices == ["RewriteFailed"] and trace.seconds == 2.3
    assert trace.passages is not None and len(trace.passages) == 2 and len(set(trace.passages)) == 2
    assert trace.expected_found is True
    assert (trace.reply_tokens.input, trace.query_tokens and trace.query_tokens.input) == (1000, 100)
    assert total.input_tokens == 1100


# ---- The choice of the models ----


def chooser(tmp_path: Path, screen: Screen) -> ProviderChooser:
    data = data_folder(tmp_path)
    repository = JsonSettingsRepository(data, FernetSecretProtector(data / "keys"))
    return ProviderChooser(screen, repository, ProviderAdder(screen, None))  # type: ignore[arg-type]


@pytest.mark.parametrize("name", ["openai/GPT-test", "OpenRouter: openai/gpt-test", "openrouter:openai/gpt-test"])
def test_a_model_is_found_by_its_name_or_with_its_provider(tmp_path: Path, name: str) -> None:
    provider = asyncio.run(chooser(tmp_path, Screen()).choose("chat", name))

    assert provider.model == "openai/gpt-test"


def test_a_name_that_names_several_models_or_none_lists_them(tmp_path: Path) -> None:
    with pytest.raises(EvalError, match="Available: OpenRouter: openai/gpt-test, OpenRouter: judge/model"):
        asyncio.run(chooser(tmp_path, Screen()).choose("chat", "OpenRouter"))


def test_without_a_name_the_list_is_shown_and_a_wrong_answer_asked_again(tmp_path: Path) -> None:
    screen = Screen("9", "2")

    provider = asyncio.run(chooser(tmp_path, screen).choose("judge", None))

    assert provider.model == "judge/model"
    assert "  1) OpenRouter (openai/gpt-test)" in screen.text and "  3) Add a language model" in screen.text
    assert "Type a number from 1 to 3." in screen.text


def test_without_a_name_and_without_a_terminal_the_tool_says_how_to_name_the_model(tmp_path: Path) -> None:
    with pytest.raises(EvalError, match="give --judge <name> or set EVAL_JUDGE_PROVIDER"):
        asyncio.run(chooser(tmp_path, Screen(interactive=False)).choose("judge", None))


def test_the_tool_reads_the_keys_of_the_site_and_never_shows_them(tmp_path: Path) -> None:
    provider = asyncio.run(chooser(tmp_path, Screen()).choose("chat", "openai/gpt-test"))

    assert provider.api_key == "sk-or-secret"
    assert "sk-or-secret" not in repr(provider)
