# Langfuse in LivingPaper

How the optional tracing of the language model calls works (PAPER-75). Why it was built this way: [decision 0009](decisions/0009-langfuse-tracing-over-opentelemetry.md).
For users, the settings are in [how-to-run.md](how-to-run.md#configuration) and [reference.md](reference.md#traces-of-the-model-calls-langfuse).

The same client also serves the evaluation tool of the characters, which sends its runs to Langfuse as experiments: see
[evals.md](evals.md#where-the-runs-go).

## What it is for

An analysis makes dozens of calls to a language model. Langfuse shows each one: which model, how many tokens, how long, whether it
failed. It is meant to tune the prompts and understand cost and errors. It is **off by default**.

## Turning it on

Set three variables (environment, `.env` for development, or `environment:` in `docker-compose.yml`):

| Variable | Role |
|---|---|
| `LANGFUSE_BASE_URL` | Address of Langfuse, for example `http://localhost:3000`. No default: the cloud address would send data to a third party. |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | Keys of a Langfuse project (Settings > API Keys). |
| `LANGFUSE_CAPTURE_CONTENT` | `false` (default): metadata only. `true`: also the prompts and replies. |

Rules checked at start (`read_langfuse_options`, `infrastructure/langfuse_tracing.py`):

- Both keys empty: tracing is off, nothing is added, nothing is exported.
- Only one key, no base URL, an address that is not absolute http(s), or a value other than `true`/`false`: the application stops at
  start with a message naming the variable (never its value, which could be a secret).
- On, the log says so with the address only. With content capture on, it is a **warning**.

## How it works

Langfuse has a Python SDK (built on OpenTelemetry), with a callback for LangChain: every call of a LangChain model or of a LangGraph
graph made with that callback becomes a trace, with its steps and its generations.

```text
application     Tracing (application/tracing.py): gives the LangChain config of a trace; NoTracing when Langfuse is off
infrastructure  LangfuseTracing (infrastructure/langfuse_tracing.py): the Langfuse client, its CallbackHandler, and a mask
                that removes the prompts and replies (unless captured) and every error message before export
                LangChainChatModel names its calls llm-call, chat-reply and chat-search-decision, with the provider name
web             app.py builds it from the variables, says so in the log, and closes it (flush) when the server stops
```

- **Nothing listens, nothing costs.** Without the keys, `NoTracing` gives an empty config: no callback is added and nothing is
  exported.
- **Tracing changes nothing in the call:** same reply, same exceptions, same tokens added to the caller's usage meter. The retries
  are below the callback, so each try is its own generation and a failed try shows as an error.

## What a trace looks like

| Trace | Where it starts | Notes |
|---|---|---|
| `book-analysis` | the LangGraph graph of an analysis | Metadata `book.id`; each node of the graph (read a part, merge the characters, a profile, the summaries) and each `llm-call` under it. |
| `connection-test` | the test of a model | Its own trace: not part of an analysis or a chat. |
| `character-chat` | one message of the chat | One trace a message (the graph: search, reply). Metadata `book.id`, `character.position`. The page invents a 32-hex id, sent with each message: it is the Langfuse **session**, so the messages of a conversation are grouped. An invalid id gives no session. In personal mode the id is not stored; in platform mode it is the id of the stored conversation. |
| `character-eval` | one try of the evaluation tool | Root span `experiment-item` with the experiment attributes; the chat and the `judge` call inside (see [evals.md](evals.md#where-the-runs-go)). |

Inside them, a generation is named `llm-call` (a whole reply), `chat-reply` (a streamed reply, with the time of its first piece,
`completion_start_time`) or `chat-search-decision` (the chat model choosing to search, `RAG_QUERY_MODE=tool`). It carries the model,
the provider name given in Settings (metadata `provider`) and the tokens; a failure is an error level, without its message.

## What is sent, and what is not

| | Default | With `LANGFUSE_CAPTURE_CONTENT=true` |
|---|---|---|
| Model, provider name, tokens, duration, step, outcome | yes | yes |
| Book id (the slug of the title), part and character numbers | yes | yes |
| Prompts and replies (text of books, character profiles, chat messages) | **no** | yes |
| Upstream error messages, API keys, base URLs of the models | never | never |

Book text and chat messages are otherwise never written to logs. Turn content capture on only for a Langfuse you control.

## Tests

- `backend/tests/infrastructure/test_langfuse_tracing.py`: the real LangChain model against a fake model server, the spans read from
  an exporter in memory: names, metadata, session, tokens, content on and off, no error message.
- `backend/tests/web/test_startup.py`: the log at start, with the address only.
- `backend/tests/evals/test_run.py`: the experiment of an evaluation run.
- No test contacts a real Langfuse or a real model.

## Trying it locally

1. Run Langfuse on your machine (see the Langfuse docs) and create a project and its keys.
2. Put the three variables in `.env` (copy `.env.example`), start the application, analyze a book.
3. Open the Langfuse UI: one `book-analysis` trace with its steps, and the generations under them. From Docker, use
   `http://host.docker.internal:3000` as the base URL.

## Adding a trace

Ask `Tracing` for a config (`tracing.config("name", metadata={...})`) and pass it to the LangChain or LangGraph call, or wrap a piece
of work with `traced(config, work)`. Put in it only ids, names of steps, counts and codes: never a title, a character name or a
passage of a book.
