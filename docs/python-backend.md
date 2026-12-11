# The Python backend

Since 0.9.0 the server of LivingPaper is written in Python (epic PAPER-116, [decision 0013](decisions/0013-move-to-python.md)).
Up to 0.8.0 it was written in .NET. This page says how the Python version is built, part by part, compared with the .NET one,
for someone who knew the .NET code or who wants to find their way in the new one. The general shape is in
[architecture.md](architecture.md).

## What did not change

- **What the user sees.** The same pages, the same HTML, CSS, scripts and fonts (moved from `wwwroot/` to `web/static/`), the
  same texts (moved from `Resources/` to `web/translations/`), the same addresses, forms and errors. The 28 browser scenarios of
  the .NET version run against the Python one.
- **The data.** Book files (`schemaVersion` 1 to 4), examples, `prompts.json`, `rag.db` and `settings.json` are read as they are;
  a book exported by one version imports in the other. Writes are still atomic. The Docker volume, port (8080) and user (uid 1654)
  are the same.
- **The rules.** Hexagonal layers and their dependencies; prompts in a file the user edits, never in the code; the same limits
  (20 MB a book, 1 MB a book file, 30 MB an export), the same retries, the same rules for addresses given by the user (http(s)
  only, no redirect followed, time limits, no upstream error body shown); keys never logged nor sent back; no book text or chat
  message in the logs.

## What the user must do

- **Enter the keys of the providers again**, once, on the settings page. ASP.NET Data Protection, which encrypted them, cannot be
  read outside .NET; Fernet (`cryptography`) replaces it, with its key in `data/keys/settings.fernet.key`. Providers, models and
  choices are kept: only the keys are asked again.
- An analysis left unfinished by 0.8.0 starts over (its steps were kept in a format the Python version does not read).
- From source: `uv run livingpaper` from `backend/` instead of `dotnet run` (port 8080 instead of 5059).

## Layer by layer

| Part | .NET (up to 0.8.0) | Python (0.9.0) |
|---|---|---|
| Project | `LivingPaper.sln`, one project per layer, NuGet, `Directory.Packages.props` | One package `livingpaper` (`backend/src/livingpaper`), one `pyproject.toml` with each dependency and its reason, `uv.lock` |
| Layers | Projects `Domain`, `Application`, `Infrastructure`, `Persistence`, `Web`; references checked by `ArchitectureTests` | Sub-packages `domain`, `application`, `infrastructure`, `persistence`, `web`, `evals`; imports checked by `tests/test_architecture.py` |
| Ports | C# interfaces (`IChatModel`, `IBookRepository`…) | `typing.Protocol` classes (`ChatModel`, `BookRepository`…): any class with the same methods fits, no inheritance |
| Domain | Records and classes | `@dataclass(frozen=True)` and enums |
| Web | ASP.NET Core, Razor Pages (`.cshtml` and page models), `Program.cs` | FastAPI (on Starlette and Uvicorn), one module of routes a page in `web/pages/`, `create_app` in `web/app.py` as the composition root |
| Views | Razor | Jinja2 templates (`web/templates/`), the same HTML; HTML is escaped by default as with Razor |
| Forms | Antiforgery of ASP.NET Core | `web/csrf.py`: a token in a cookie and in the form, checked on every POST |
| Configuration | `appsettings.json`, options classes | Environment variables read by Pydantic (`pydantic-settings`, `web/config.py`); `.env` in development; an invalid value stops the start with its name |
| Calls to models | A hand-written OpenAI-compatible client (`HttpClient`, SSE parsing, retries) | LangChain: `ChatOpenAI` and `OpenAIEmbeddings` on an `httpx` client that follows no redirect, behind `RetryingChatModel` (3 retries, growing delays) |
| List of models | `GET /models` by hand | The same, `infrastructure/model_catalog.py` (and `/embeddings/models` for OpenRouter) |
| Analysis | A pipeline of steps, each result saved in a steps file | A LangGraph graph; its state kept after each step by LangGraph's SQLite checkpointer (`data/analysis.db`) |
| Background work | A hosted `BackgroundService` and a channel | `AnalysisWorker` (`web/analysis_worker.py`): an asyncio task started with the application, one book at a time |
| Chat | `ChatService` streaming NDJSON | `CharacterChat`: a small LangGraph graph whose custom stream is written as NDJSON; the same page and script |
| Passages | `Microsoft.Data.Sqlite` and the sqlite-vec extension | `sqlite3` of Python and the `sqlite-vec` package: the same `rag.db`, the same tables |
| EPUB / PDF | `System.IO.Compression` and XML, PdfPig | `zipfile` and `defusedxml`, `pdfminer.six` |
| Encryption of keys | ASP.NET Data Protection | Fernet (`cryptography`) |
| Tracing | OpenTelemetry activities, exported to Langfuse | The Langfuse SDK and its LangChain callback ([langfuse.md](langfuse.md)) |
| Evaluation tool | `tools/LivingPaper.Evals`, a console project | `livingpaper-evals` (`evals/`), the same commands, files and outputs ([evals.md](evals.md)) |
| Tests | xUnit v3, Shouldly, `WebApplicationFactory`, Playwright for .NET | pytest with `assert` and hand-written fakes, FastAPI's `TestClient`, Playwright for Python (`tests/e2e`) |
| Style and types | Compiler, analyzers, warnings as errors | Ruff (style and layout), mypy strict (types), warnings as errors in the tests |
| Image | `mcr.microsoft.com/dotnet/aspnet` | `python:3.12-slim-bookworm`, environment built by uv in a first stage |

## The analysis, as a graph

```mermaid
flowchart LR
    S((start)) -->|one Send a part| R[read_part]
    R --> M[merge]
    M -->|one Send a character| P[profile]
    M --> U[summary]
    M --> T[story]
    P --> L[plot]
    U --> L
    T --> L
    L --> X[passages]
    X --> E((end))
```

- **read_part**: one call a part of the book, several at once (`Send`); at most `ANALYSIS_PARALLEL_CALLS` calls run at the same
  time. With a model for vectorization, a part is read as numbered passages and the notes of the part say which passages make
  each scene.
- **merge**: the characters of all the parts are merged into the 10 most important (`{maxCharacters}`).
- **profile**, **summary**, **story**: run side by side: one profile a character, the summary of the book (era, place, tone), the
  story of the whole book scene by scene.
- **plot**: the short summary of the plot, written from the story.
- **passages**: with a model for vectorization, the passages are saved with their scenes in `rag.db` and turned into vectors; a
  failure there does not fail the analysis.

After each step, LangGraph writes the state in `data/analysis.db`. A failed or cut analysis (a model that refuses, a restart of
the server) is retried from the library and starts again at the first step not finished; the state is deleted once the book is
done. An analysis that makes no progress for 10 minutes is marked as interrupted.

## The chat, as a graph

```mermaid
flowchart LR
    S((start)) -->|"recent, rewrite, last"| F[find]
    S -->|"tool"| D[decide]
    F --> A[answer]
    D -->|search, or no tools| A
    D -->|answered at once| E((end))
    A --> E
```

- **find**: for a book indexed with the model chosen for vectorization, the passages that answer the message (the modes of
  `RAG_QUERY_MODE`: `recent`, `rewrite`, `last`); otherwise nothing, and the story of the book is used.
- **decide** (`RAG_QUERY_MODE=tool`, new in the Python version): the chat model gets a search tool. It answers at once, or says
  what to search, and the passages found go to the reply. A model or a provider that does not take tools gets the passages of the
  `recent` mode.
- **answer**: the prompt is built from the sheet of the character and the story, or the passages (with the short plot), then the
  reply is streamed piece by piece. Notices (passages not found, a search that failed) go with it.

Each message is one run of the graph; nothing is stored. With Langfuse on, it is one trace, grouped with the other messages of
the conversation by its session.

## Where to start reading

1. `web/app.py`: `create_app` reads the settings, builds every adapter and use case, and plugs the routes.
2. `web/pages/library.py`, then `templates/library.html`: a page from the request to the HTML.
3. `application/book_service.py`: adding a book; then `application/book_analyzer.py`: the graph above.
4. `application/character_chat.py` and `web/pages/chat.py`: the chat, from the graph to the NDJSON stream.
5. `tests/web/test_library_page.py` and `tests/application/`: how a use case is tested with fakes.
