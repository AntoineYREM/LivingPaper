# Third-party notices

LivingPaper is under the AGPL-3.0 (see `LICENSE`). It uses the components below, under licenses that can be combined with it.
The continuous integration fails if a NuGet package, direct or transitive, has a license that is not on a list of permissive
licenses (`.github/scripts/check-licenses.py`).

## In the application

| Component | License | Use |
|---|---|---|
| [.NET and ASP.NET Core](https://github.com/dotnet/aspnetcore) (Microsoft) | MIT | Runtime, web framework, Data Protection, logging |
| [PdfPig](https://github.com/UglyToad/PdfPig) 0.1.16 | Apache-2.0 | Reads the text of PDF books. Pure .NET. |
| [Microsoft.Data.Sqlite](https://github.com/dotnet/efcore) 11.0.0 (Microsoft) | MIT | Access to the database of the passages of the books |
| [SQLitePCLRaw](https://github.com/ericsink/SQLitePCL.raw) 3.0.5 (Eric Sink) | Apache-2.0 | Binding of .NET to SQLite, brought by Microsoft.Data.Sqlite |
| [SQLite](https://sqlite.org/copyright.html) 3.53.4 | Public domain | Database engine embedded in the application. Native library. |
| [sqlite-vec](https://github.com/asg017/sqlite-vec) 0.1.7-alpha.2.1 (Alex Garcia) | MIT or Apache-2.0 | SQLite extension that compares vectors. Native library, prerelease. |
| [EB Garamond](https://github.com/octaviopardo/EBGaramond12) (The EB Garamond Project Authors) | SIL OFL 1.1 | Typeface, served by the application itself (`wwwroot/fonts`, license in `OFL.txt`) |

The Docker image is built on the Microsoft .NET images (`mcr.microsoft.com/dotnet/aspnet`), which hold Debian packages under
their own licenses.

## The Python version (in progress, `backend/`)

The server is being rewritten in Python (epic PAPER-116); it is not shipped yet. Its direct dependencies:

| Component | License | Use |
|---|---|---|
| [FastAPI](https://github.com/fastapi/fastapi) and [Starlette](https://github.com/encode/starlette) | MIT, BSD-3-Clause | Web framework |
| [Jinja2](https://github.com/pallets/jinja) and MarkupSafe | BSD-3-Clause | Templates of the pages |
| [Pydantic](https://github.com/pydantic/pydantic) and [pydantic-settings](https://github.com/pydantic/pydantic-settings) | MIT | Validation, configuration from environment variables |
| [python-multipart](https://github.com/Kludex/python-multipart) | Apache-2.0 | Reading forms |
| [Uvicorn](https://github.com/encode/uvicorn) | BSD-3-Clause | Server |
| [cryptography](https://github.com/pyca/cryptography) | Apache-2.0 OR BSD-3-Clause | Encrypting the API keys (Fernet) |
| [LangChain](https://github.com/langchain-ai/langchain) (`langchain-openai`, `langchain-core`, with `langsmith`) | MIT | Calls to the models |
| [OpenAI Python library](https://github.com/openai/openai-python) | Apache-2.0 | The OpenAI-compatible API, under LangChain |
| [tiktoken](https://github.com/openai/tiktoken) | MIT | Brought by `langchain-openai`; not used to cut texts |
| [httpx2](https://github.com/encode/httpx) | BSD-3-Clause | HTTP client of the calls to providers |
| [pdfminer.six](https://github.com/pdfminer/pdfminer.six) | MIT | Reading the text of a PDF |
| [defusedxml](https://github.com/tiran/defusedxml) | PSF-2.0 | Reading the XML of an EPUB safely |
| [LangGraph](https://github.com/langchain-ai/langgraph) (`langgraph`, `langgraph-checkpoint`, `langgraph-checkpoint-sqlite`, with `langgraph-prebuilt` and `langgraph-sdk`) | MIT | The analysis as a graph of steps, kept in SQLite |
| [aiosqlite](https://github.com/omnilib/aiosqlite) | MIT | SQLite on the event loop, under the checkpointer |
| [ormsgpack](https://github.com/aviramha/ormsgpack) | Apache-2.0 or MIT | Brought by LangGraph: the format of the steps kept |
| [meteorjson](https://pypi.org/project/meteorjson/) | Apache-2.0, MIT or MPL-2.0 | Brought by LangGraph; not used directly |
| [sqlite-vec](https://github.com/asg017/sqlite-vec) | MIT or Apache-2.0 | SQLite extension that compares vectors: the passages of books in `data/rag.db` |
| [Langfuse Python SDK](https://github.com/langfuse/langfuse-python) (`langfuse`, with OpenTelemetry under Apache-2.0) | MIT | Optional traces of the model calls, and the runs of the evaluation tool as experiments; nothing is sent without the `LANGFUSE_*` variables |
| [python-dotenv](https://github.com/theskumar/python-dotenv) | BSD-3-Clause | Reading `.env` in development, for the variables pydantic-settings does not read |

For development only: pytest (MIT), Ruff (MIT), mypy (MIT, with pathspec under MPL-2.0), types-defusedxml (Apache-2.0), Playwright for
Python (Apache-2.0, with greenlet under MIT; it downloads Chromium for the browser tests).

## For development and tests only (not shipped)

| Component | License |
|---|---|
| [xUnit v3](https://github.com/xunit/xunit) | Apache-2.0 |
| [Shouldly](https://github.com/shouldly/shouldly) | BSD-3-Clause |
| [Playwright for .NET](https://github.com/microsoft/playwright-dotnet) (drives Chromium in the end-to-end tests; downloads Chromium and the Playwright driver on first run) | MIT |
| [Microsoft.Testing.Platform](https://github.com/microsoft/testfx), `Microsoft.AspNetCore.Mvc.Testing` | MIT |

## The examples

The files of `examples/` are under CC0 1.0 (see `examples/LICENSE`). The books they describe are in the public domain.
