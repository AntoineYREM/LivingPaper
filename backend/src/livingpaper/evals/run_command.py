"""The `run` command (EvalCommand in .NET): the same pieces as the site (settings, prompts, examples, the chat), assembled for one
run. The site does not need to be running. The data folder is the site's: the models and their encrypted keys are read from it, and
the prompts too, so the character is played with the prompts you edited. Every run is saved in evals/runs/. When Langfuse is
configured (LANGFUSE_*), the run is also sent to it: the dataset, one trace per try, the grades as scores. A problem with Langfuse
never loses the run: it is saved first, and the tool says what went wrong."""

import sys
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from livingpaper.application.character_chat import CharacterChat
from livingpaper.application.chat_models import ConversationModelFactory, EmbeddingModelFactory, UsageMeter
from livingpaper.application.chat_options import RagOptions
from livingpaper.application.connection_tester import LlmConnectionTester
from livingpaper.application.connections import ModelCatalog
from livingpaper.application.passage_retriever import PassageRetriever
from livingpaper.application.prompts import PromptFileError
from livingpaper.application.settings_service import SettingsService
from livingpaper.application.tracing import NoTracing, Tracing
from livingpaper.domain.book import Book, BookId, Character
from livingpaper.domain.providers import LlmProvider
from livingpaper.evals.experiment import ExperimentContext, LangfuseExperimentTracer
from livingpaper.evals.files import EvalError, data_folder, evals_folder, find_in_repository
from livingpaper.evals.judge import ModelJudge, read_judge_prompt
from livingpaper.evals.langfuse_api import ENVIRONMENT, LangfuseApi, Score
from livingpaper.evals.options import RunOptions
from livingpaper.evals.providers import ProviderAdder, ProviderChooser, Terminal
from livingpaper.evals.questions import QuestionSet, read_questions
from livingpaper.evals.recorder import RetrievalRecorder, check_passages
from livingpaper.evals.records import (
    EvalResult,
    RunJudge,
    RunModel,
    RunRecord,
    RunRetrieval,
    RunTokens,
    TokenUsage,
    new_run_id,
    save_run,
)
from livingpaper.evals.replier import ChatReplier, ChosenModels, EvalTracing
from livingpaper.evals.report import summarize, write_report
from livingpaper.evals.runner import EvalRunner, ExperimentTracer, NoExperimentTracer
from livingpaper.infrastructure.fernet_secret_protector import FernetSecretProtector
from livingpaper.infrastructure.langchain_models import LangChainChatModelFactory, LangChainEmbeddingModelFactory
from livingpaper.infrastructure.langfuse_tracing import (
    LangfuseOptions,
    LangfuseSettingsError,
    LangfuseTracing,
    read_langfuse_options,
)
from livingpaper.infrastructure.model_catalog import OpenAiCompatibleModelCatalog
from livingpaper.persistence.json_book_repository import JsonBookRepository
from livingpaper.persistence.json_example_catalog import JsonExampleCatalog
from livingpaper.persistence.json_settings_repository import JsonSettingsRepository
from livingpaper.persistence.prompt_file import FilePromptProvider, ensure_prompt_file
from livingpaper.persistence.sqlite_passage_index import FILE_NAME as PASSAGES_FILE_NAME
from livingpaper.persistence.sqlite_passage_index import SqlitePassageIndex
from livingpaper.web.config import Settings

DATASET_DESCRIPTION = "Questions put to a character of an example book (LivingPaper evaluation tool)."


@dataclass
class RunParts:
    """What a run is made with, replaced in the tests by fakes: no real provider and no Langfuse is ever reached."""

    chat_models: ConversationModelFactory
    embedding_models: EmbeddingModelFactory
    catalog: ModelCatalog
    langfuse_api: Callable[[LangfuseOptions], LangfuseApi] = LangfuseApi
    langfuse_tracing: Callable[[LangfuseOptions], LangfuseTracing] = lambda options: LangfuseTracing(options, ENVIRONMENT)


def default_parts(options: RunOptions) -> RunParts:
    return RunParts(
        LangChainChatModelFactory(max_output_tokens=options.max_output_tokens),
        LangChainEmbeddingModelFactory(),
        OpenAiCompatibleModelCatalog(),
    )


async def run_evaluation(
    options: RunOptions,
    terminal: Terminal,
    environment: Mapping[str, str],
    parts: RunParts | None = None,
    out: TextIO | None = None,
    current: Path | None = None,
    runs_folder: Path | None = None,
) -> int:
    """current: the folder the data folder is looked for from; runs_folder: where the run is saved (evals/runs/ of the
    repository). Both for the tests."""
    parts = parts or default_parts(options)
    out = out or sys.stdout
    data_directory = data_folder(environment.get("DATA_DIRECTORY"), current or Path.cwd())
    terminal.write_line(f"Data folder: {data_directory}")

    questions = read_questions(_locate(options.questions_path, "evals/bovary/questions.json", "questions file"))
    judge_prompt = read_judge_prompt(_locate(options.judge_prompt_path, "evals/judge.json", "judge file"))
    langfuse = None if options.local_only else _read_langfuse(environment)
    if judge_prompt.needs_expected_answer:
        unanswered = next((item for item in questions.items if not item.expected_output), None)
        if unanswered is not None:
            raise EvalError(
                f"This judge compares each reply with an expected answer, and the question {unanswered.id} has no expectedOutput."
            )

    prompts_path = _resolved(options.prompts_path) if options.prompts_path is not None else None
    # With another prompts file, the prompts of the data folder are not used: they are left as they are.
    try:
        if prompts_path is None:
            ensure_prompt_file(data_directory, Settings().default_prompts_file)
        elif not prompts_path.is_file():
            raise EvalError(f"The prompts file {prompts_path.name} does not exist.")
        prompts = FilePromptProvider(data_directory, prompts_path)
        prompts_hash = prompts.chat_fingerprint()
    except PromptFileError as error:
        raise EvalError(str(error)) from None

    repository = JsonSettingsRepository(data_directory, FernetSecretProtector(data_directory / "keys"))
    chat_models = parts.chat_models
    embedding_models = parts.embedding_models
    tester = LlmConnectionTester(chat_models, embedding_models, prompts)
    settings = SettingsService(repository, tester, parts.catalog)

    book, character = _find_character(questions, options.book_data_path, environment)
    chooser = ProviderChooser(terminal, repository, ProviderAdder(terminal, settings))
    chat_provider = await chooser.choose("chat", options.chat_provider)
    judge_provider = await chooser.choose("judge", options.judge_provider)

    # Everything the search needs is checked before the first call, so that no run is paid for and then found to be useless.
    embedding_provider: LlmProvider | None = None
    index: SqlitePassageIndex | None = None
    search = options.retrieval
    if search is not None:
        if search.embedding_url is not None:
            embedding_provider = LlmProvider(
                uuid.uuid4().hex, f"{search.embedding} (no key)", search.embedding_url, "", search.embedding
            )
        else:
            embedding_provider = await chooser.choose("embedding", search.embedding)
        index = SqlitePassageIndex(_resolved(options.book_data_path or ".") / PASSAGES_FILE_NAME)
        check_passages(index, book, embedding_provider.model, questions)

    started_at = datetime.now(UTC)
    run_id = new_run_id(started_at, chat_provider.model)
    metadata = {
        "chat_provider": chat_provider.name,
        "chat_model": chat_provider.model,
        "judge_provider": judge_provider.name,
        "judge_model": judge_provider.model,
        "judge_prompt_version": judge_prompt.version,
        "repeats": str(options.repeats),
        "character": character.name,
        "prompts_hash": prompts_hash,
    }
    if options.label is not None:
        metadata["label"] = options.label
    run_retrieval = (
        RunRetrieval(embedding_provider.model, str(search.mode), search.passages)
        if search is not None and embedding_provider is not None
        else None
    )
    if run_retrieval is not None:
        metadata |= {
            "embedding_model": run_retrieval.embedding_model,
            "query_mode": run_retrieval.query_mode,
            "passages": str(run_retrieval.passages),
        }

    # Langfuse is prepared before the run: a wrong key is found now, not after the cost of the run.
    api = parts.langfuse_api(langfuse) if langfuse is not None else None
    lf_tracing = parts.langfuse_tracing(langfuse) if langfuse is not None else None
    tracer: ExperimentTracer = NoExperimentTracer()
    tracing: Tracing = NoTracing()
    try:
        if api is not None and lf_tracing is not None:
            prepared = await _prepare_langfuse(api, lf_tracing, questions, run_id, metadata, terminal)
            if prepared is not None:
                tracer, tracing = prepared, EvalTracing(lf_tracing)

        chat_meter, judge_meter = UsageMeter(), UsageMeter()
        recorder = (
            RetrievalRecorder(chat_models, total=chat_meter)
            if index is None
            else RetrievalRecorder(chat_models, embedding_models, index, chat_meter)
        )
        chosen = ChosenModels(chat_provider, embedding_provider)
        rag = RagOptions(mode=search.mode, passages=search.passages) if search is not None else RagOptions()
        retriever = (
            PassageRetriever(recorder.passage_index(), chosen, recorder.embedding_models(), recorder, prompts, rag)
            if search is not None
            else None
        )
        chat = CharacterChat(chosen, recorder, prompts, retriever, rag, tracing)
        runner = EvalRunner(
            ChatReplier(chat, book, character, recorder),
            ModelJudge(chat_models, judge_provider, judge_prompt, character.name, book.title, judge_meter, tracing),
            tracer,
        )

        total = len(questions.items) * options.repeats
        terminal.write_line()
        terminal.write_line(f"{character.name} ({book.title}) answers with {chat_provider.name} ({chat_provider.model}).")
        terminal.write_line(f"{judge_provider.name} ({judge_provider.model}) judges, prompt version {judge_prompt.version}.")
        label = "" if options.label is None else f', label "{options.label}"'
        terminal.write_line(f"Chat prompts {prompts_hash}{label}.")
        terminal.write_line(
            "The character reads the whole story."
            if run_retrieval is None
            else f"The character reads {run_retrieval.passages} passages found with {run_retrieval.embedding_model}, query mode "
            f"{run_retrieval.query_mode}."
        )
        terminal.write_line(f"{len(questions.items)} questions, {options.repeats} times each: {total} answers to grade.")
        terminal.write_line()

        done = 0

        def progress(result: EvalResult) -> None:
            nonlocal done
            done += 1
            shown = str(result.score) if result.score is not None else result.failure
            terminal.write_line(f"[{done}/{total}] {result.question_id}: {shown}")

        results = await runner.run(questions, options.repeats, progress)

        chat_tokens, judge_tokens = TokenUsage.of(chat_meter), TokenUsage.of(judge_meter)
        record = RunRecord(
            run_id,
            started_at,
            datetime.now(UTC),
            questions.dataset,
            questions.book_id,
            character.name,
            options.repeats,
            RunModel(chat_provider.name, chat_provider.model),
            RunJudge(judge_provider.name, judge_provider.model, judge_prompt.version, judge_prompt.score_name),
            RunTokens(chat_tokens, judge_tokens),
            results,
            options.label,
            prompts_hash,
            run_retrieval,
        )
        # Saved before anything is sent: whatever happens next, the run is kept.
        path = save_run(runs_folder or evals_folder() / "runs", record)

        summary = summarize(results, list(dict.fromkeys(item.category for item in questions.items)))
        write_report(out, summary, results, chat_tokens, judge_tokens)
        out.flush()
        terminal.write_line()
        terminal.write_line(f"Run saved: {path}")

        if api is not None and lf_tracing is not None and not isinstance(tracer, NoExperimentTracer):
            await _send_scores(api, lf_tracing, record, terminal)
        return 0 if summary.scored > 0 else 1
    finally:
        if api is not None:
            await api.aclose()
        if lf_tracing is not None:
            lf_tracing.shutdown()


def _resolved(path: str) -> Path:
    return Path(path).resolve()


def _read_langfuse(environment: Mapping[str, str]) -> LangfuseOptions | None:
    try:
        return read_langfuse_options(environment)
    except LangfuseSettingsError as error:
        # The message names the variable, never its value. --local-only skips Langfuse.
        raise EvalError(f"{error} (Use --local-only to run without Langfuse.)") from None


async def _prepare_langfuse(
    api: LangfuseApi,
    tracing: LangfuseTracing,
    questions: QuestionSet,
    run_id: str,
    metadata: dict[str, str],
    terminal: Terminal,
) -> LangfuseExperimentTracer | None:
    """Creates the dataset and its items (found again by their ids, so never duplicated). None, with a message, when Langfuse
    cannot be used: the run then goes on without it."""
    try:
        dataset_id = await api.ensure_dataset(questions.dataset, DATASET_DESCRIPTION)
        for question in questions.items:
            await api.upsert_item(questions.dataset, question)
    except EvalError as error:
        terminal.write_line(f"Langfuse will not be used for this run: {error}")
        return None
    terminal.write_line(f"Langfuse: dataset {questions.dataset} ready ({len(questions.items)} items), experiment {run_id}.")
    context = ExperimentContext(run_id, questions.dataset, dataset_id, DATASET_DESCRIPTION, metadata)
    return LangfuseExperimentTracer(tracing.client, context)


def scores_of(run: RunRecord) -> list[Score]:
    """Only what was graded and has a place in Langfuse: a failed try has no score, and a run made without Langfuse has no trace
    to attach one to."""
    return [
        Score(
            f"{run.id}-{result.question_id}-{result.repeat}",
            result.trace_id,
            result.span_id,
            run.judge.score_name,
            float(result.score),
            result.reason if result.reason and result.reason.strip() else None,
            ENVIRONMENT,
            run.judge.prompt_version,
        )
        for result in run.results
        if result.score is not None and result.trace_id is not None and result.span_id is not None
    ]


async def _send_scores(api: LangfuseApi, tracing: LangfuseTracing, record: RunRecord, terminal: Terminal) -> None:
    """The traces are sent in the background: they are flushed first, then the scores (which point at the traces)."""
    try:
        tracing.flush()
        scores = scores_of(record)
        await api.post_scores(scores)
    except EvalError as error:
        terminal.write_line(f"Langfuse: the scores could not be sent ({error}). The run is saved in the file above.")
        return
    terminal.write_line(
        f'Langfuse: {len(scores)} scores sent. Look in the Datasets / Experiments page, environment "{ENVIRONMENT}".'
    )


def _locate(given: str | None, default_relative_path: str, what: str) -> Path:
    if given is not None:
        return Path(given)
    found = find_in_repository(default_relative_path)
    if found is None:
        raise EvalError(f"The {what} {default_relative_path} was not found: run the tool from the repository, or give its path.")
    return found


def _find_character(questions: QuestionSet, book_data: str | None, environment: Mapping[str, str]) -> tuple[Book, Character]:
    book_id = BookId.parse(questions.book_id)
    book: Book | None
    if book_data is not None:
        book = JsonBookRepository(Path(book_data).resolve() / "books").get(book_id)
        if book is None:
            raise EvalError(f"The book {questions.book_id} was not found in the library of the folder given to --book-data.")
    else:
        configured = environment.get("EXAMPLES_DIRECTORY")
        examples = Path(configured).resolve() if configured else find_in_repository("examples")
        if examples is None:
            raise EvalError("The examples folder was not found: run the tool from the repository, or set EXAMPLES_DIRECTORY.")
        book = JsonExampleCatalog(examples).get(book_id)
        if book is None:
            raise EvalError(f"The example book {questions.book_id} was not found in the examples folder.")
    wanted = questions.character.casefold()
    character = next((candidate for candidate in book.characters if candidate.name.casefold() == wanted), None)
    if character is None:
        names = ", ".join(candidate.name for candidate in book.characters)
        raise EvalError(f"{book.title} has no character named {questions.character}. Its characters: {names}.")
    return book, character
