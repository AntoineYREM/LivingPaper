# Third-party notices

LivingPaper is under the AGPL-3.0 (see `LICENSE`). It uses the components below, under licenses that can be combined with it.
The continuous integration fails if a Python package shipped with the application, direct or transitive, has a license that is not on
a list of permissive licenses (`.github/scripts/check-licenses.py`).

## In the application

The direct dependencies of `backend/pyproject.toml` (each one with the reason it is there), and what they bring that matters:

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
| [SQLite](https://sqlite.org/copyright.html), through the `sqlite3` module of Python | Public domain | Database engine embedded in the application |
| [EB Garamond](https://github.com/octaviopardo/EBGaramond12) (The EB Garamond Project Authors) | SIL OFL 1.1 | Typeface, served by the application itself (`backend/src/livingpaper/web/static/fonts`, license in `OFL.txt`) |
| [Langfuse Python SDK](https://github.com/langfuse/langfuse-python) (`langfuse`, with OpenTelemetry under Apache-2.0) | MIT | Optional traces of the model calls, and the runs of the evaluation tool as experiments; nothing is sent without the `LANGFUSE_*` variables |
| [python-dotenv](https://github.com/theskumar/python-dotenv) | BSD-3-Clause | Reading `.env` in development, for the variables pydantic-settings does not read |
| [argon2-cffi](https://github.com/hynek/argon2-cffi) (with argon2-cffi-bindings) | MIT | Argon2id hashes of the admin password and the recovery codes |
| [qrcode](https://github.com/lincolnloop/python-qrcode) | BSD-3-Clause | The QR code of the admin TOTP secret, shown once by `create-admin` |

The Docker image is built on the official Python images (`python:3.12-slim-bookworm`), which hold Debian packages under their own
licenses, and uses [uv](https://github.com/astral-sh/uv) (MIT or Apache-2.0) to build its environment.

## For development and tests only (not shipped)

| Component | License |
|---|---|
| [pytest](https://github.com/pytest-dev/pytest) | MIT |
| [Ruff](https://github.com/astral-sh/ruff) | MIT |
| [mypy](https://github.com/python/mypy) (with pathspec under MPL-2.0) | MIT |
| types-defusedxml | Apache-2.0 |
| [Playwright for Python](https://github.com/microsoft/playwright-python) (with greenlet under MIT; drives Chromium in the browser tests and downloads it on first run) | Apache-2.0 |

## The examples

The files of `examples/` are under CC0 1.0 (see `examples/LICENSE`). The books they describe are in the public domain.
