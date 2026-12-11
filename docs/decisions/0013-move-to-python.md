# 0013. The server is written in Python

**Status:** accepted (0.9.0). It changes the stack of the first notes, not their decisions: the data stay JSON files (0001), the
models any OpenAI-compatible API (0002), the prompts a file the user edits (0003). It replaces the way 0009 sends traces.

## Context

Up to 0.8.0 the server was written in .NET (ASP.NET Core, Razor Pages, a hand-written OpenAI-compatible client, a pipeline of
analysis steps saved in a file). The part of the project that grows is the work with language models: an analysis made of many
calls that must resume after a failure, a chat that searches the passages of a book, tracing, evaluation. Python is where these
tools live and are maintained first (LangChain, LangGraph, the SDK of Langfuse), and it is the language most people who would
contribute to such a project read. The maintainer also wanted to master that ecosystem.

## Decision

- Rewrite the server in **Python 3.12**, step by step (PAPER-117 to PAPER-127), next to the .NET code, until it does everything the
  same; then remove the .NET code (PAPER-128).
- **FastAPI** for the routes, **Jinja2** for the templates (the same HTML, CSS and JavaScript as the Razor pages, so the interface
  does not change), **Pydantic** for the configuration, **uv** for the project, **pytest**, **Ruff** and **mypy** (strict).
- **LangChain** (`ChatOpenAI`, `OpenAIEmbeddings`) in place of the hand-written client, with the same rules: no redirect followed,
  time limits, no upstream error body shown, retries of passing failures.
- **LangGraph** where a graph does real work: the analysis (parts read in parallel, the state kept after each step in SQLite, so an
  analysis resumes where it stopped) and the chat (search, then reply; and a new mode where the model searches with a tool).
- The hexagonal architecture is kept: the same layers as packages, ports as `typing.Protocol`, checked by a test.
- **The data do not change**: book files, examples, prompts, `rag.db` and settings are read as they are, and the image runs as the
  same user, so an existing volume keeps working. Only the API keys must be entered again: ASP.NET Data Protection cannot be read
  outside .NET, and Fernet (`cryptography`) replaces it.
- Langfuse is used through its Python SDK and LangChain callback rather than hand-made OpenTelemetry spans, with the same rules of
  what is sent.

## Consequences

- The keys of the providers are entered again once, after the update. An analysis left unfinished by 0.8.0 starts over.
- The evaluation tool is a Python command (`livingpaper-evals`) with the same files and outputs (its pages and charts are compared
  byte for byte with those of the .NET tool in the tests).
- Going back to 0.8.0 is possible with its image on the same volume, entering the keys again there.
- How each part maps from the .NET version: [python-backend.md](../python-backend.md).
