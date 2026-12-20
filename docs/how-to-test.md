# How to test LivingPaper

## Run the tests

From `backend/`, with [uv](https://docs.astral.sh/uv/):

```bash
uv sync                          # once: installs Python 3.12 if needed, and the dependencies
uv run pytest                    # every test, browser tests included
uv run pytest tests/web          # one folder
uv run pytest -k csrf            # the tests whose name holds "csrf"
uv run pytest --ignore=tests/e2e # all but the browser tests (about a minute faster)
uv run ruff check                # style and common mistakes
uv run ruff format --check       # layout
uv run mypy                      # types (strict)
```

All of them must pass. The tests use **pytest**; warnings are errors (`filterwarnings = error` in `pyproject.toml`), so a
resource left open or a deprecated call fails the test that caused it.

## What is tested, and where

The folders of `backend/tests` mirror the package `livingpaper`:

| Folder | What it covers |
|---|---|
| `tests/domain` | The business rules |
| `tests/application` | The use cases, with every port faked (`tests/analysis_fakes.py`, `tests/chat_fakes.py`, `tests/llm_fakes.py`): the analysis and the chat graphs, the settings, import and export |
| `tests/infrastructure` | The LangChain models against a fake HTTP server (`httpx2.MockTransport`), EPUB and PDF reading, encryption, the traces sent to Langfuse (read from an exporter in memory), SMTP against a fake server on localhost |
| `tests/persistence` | JSON files: atomic writes, tolerant reading, prompts, examples, export format, SQLite (passages, analysis steps), files written by the .NET versions |
| `tests/web` | The pages and endpoints through FastAPI's `TestClient`, with a temporary data directory; translations; the design system (contrast of the tokens, one animation, fonts) |
| `tests/evals` | The evaluation tool: its files, the runner, the reports, a whole run with fake models and a fake Langfuse, and its outputs compared with pages and pictures of the .NET tool (`golden/`, `docs/images/evals`) |
| `tests/e2e` | Journeys in a real Chromium (Playwright), against the application on a real port and a fake language model |
| `tests/test_architecture.py` | The rule of dependencies between layers |

**No test calls a real AI provider**, and none reads your `.env`. The tests of the web application build an application per test
with `create_app`, each with its own temporary data directory.

## End-to-end tests (a real browser)

`tests/e2e` drives **Chromium** with [Playwright for Python](https://playwright.dev/python/). Each test starts the application for
real, in a thread, on a free local port with its own temporary data directory, and a **fake language model** (`fake_llm.py`): a
small OpenAI-compatible server that answers from the text of the prompts (the connection test, the analysis, the profiles, the chat,
streamed, a teacher summary). Nothing leaves your machine, and no book under copyright is used (the EPUB is made by the test, with a text written for
it, `book_file.py`).

```bash
uv run pytest tests/e2e
```

**The first run downloads Chromium** (about 130 MB, into `%LOCALAPPDATA%\ms-playwright` or `~/.cache/ms-playwright`) and the next
ones reuse it. On a Linux machine that lacks the libraries of Chromium, set `E2E_INSTALL_DEPS=1` to install them too, or run
`uv run playwright install --with-deps chromium` (the CI does).

What the tests cover:

1. **Connect a provider**: one that refuses the key when asked for its models saves nothing and keeps what was typed (not
   the key); a working one leads to its models, two are kept, one is chosen for the chat, and the key is nowhere in the page.
2. **Analyze a book**: the library shows the analysis running with its progress, then by itself shows it analyzed; the page of the book
   shows the summary and the characters.
3. **Chat**: the reply is seen half written and then complete (the fake model holds its reply to prove the streaming); the model is
   given the sheet of the character and the story; a refusal of the model is shown in the window and the message goes back in the
   field. With a model for vectorization, the book is indexed and the chat gives passages instead of the story.
4. **Examples**: an example opens read only and you chat with one of its characters.
5. **On a phone** (390 × 844, touch): settings, library, examples, a book and the chat never scroll sideways and the Send button is
   inside the screen.
6. **The chat on a small screen** (390 × 844 and 360 × 640): the page never scrolls, an opening is sent at once,
   and the field grows with its text, also in a browser without `field-sizing`.
7. **The way to a conversation**: from an empty library, the first chat button is on the first screen of the book and of the
   character; the way back is easy to touch.
8. **The end of a conversation**: a reply cut in the middle stays and is said to be interrupted, the next message does not
   carry it, and leaving a conversation asks first.
9. **A refused form, without JavaScript**: the summary of the error is on the screen, has the focus and leads to the field.
10. **The settings and the models of a provider**: with JavaScript, the search answers as one types and keeping a model
    does not reload the page, and a list of the settings is walked with the keyboard; on a phone without it, a provider is
    connected, searched and a model kept, with nothing wider than the screen.
11. **The progress of an analysis**: the step at work moves, through the refreshes of the page; nothing moves for who asks
    for less motion, or when the page can no longer follow.
12. **Platform mode, stored conversations** (`tests/web/test_stored_conversations.py`): a visitor message and its reply
    are stored; the admin lists, reads and deletes a conversation; another visitor cannot open it by its id.
13. **Platform mode, visitor home** (`tests/e2e/test_visitor_chat.py`): on desktop and on a phone, the admin offers an
    example and 3 featured characters; a visitor chats; when the visitor budget is spent the chat says the characters
    are resting. Fake LLM and a fake moderator only.
14. **Platform mode, admin sign-in** (`tests/e2e/test_admin_sign_in.py`): on desktop and on a phone, the admin signs in
    with a password and a TOTP code, opens the settings, and signs out.
15. **Platform mode, teacher accounts** (`tests/e2e/test_teacher_accounts.py`): on desktop and on a phone, a teacher
    asks, the admin approves, the invitation link sets a password, and the teacher is signed in. The test uses a fake
    mailer. A signed-in teacher stays under the visitor chat limits (`tests/web/test_teacher_visitor_limits.py`).
16. **Platform mode, classes** (`tests/e2e/test_classes.py`): on desktop and on a phone, a teacher creates a class with
    two books and sees its code. The checkbox is required. The 11th class, the owner checks and the monthly caps are in
    `tests/web/test_classes.py`.
17. **Platform mode, students** (`tests/e2e/test_students.py`): on desktop and on a phone, a student enters by the Class
    tab, chats, comes back with the 4-digit code, and continues the conversation.
18. **Platform mode, teacher dashboard** (`tests/e2e/test_teacher_dashboard.py`): on desktop and on a phone, the class
    page shows "Online" and a kill switch alert in red; the teacher reads a conversation and asks a summary.

When a test fails it keeps a **screenshot and a trace** in `backend/e2e-artifacts` (or in the folder of `E2E_ARTIFACTS`); the CI
uploads them as the artifact `e2e-failures`. Open a trace with `uv run playwright show-trace trace.zip`. To watch the browser, set
`headless=False` in the `browser` fixture (`tests/e2e/conftest.py`) for a moment.

These tests are never skipped to make a build pass. If one is flaky, fix the wait (Playwright waits for what you assert) instead.

## How to write a test

- **Test first** for any business logic or bug fix: a failing test, then the minimal code, then refactor.
- **Arrange, Act, Assert**, one subject per test, a name that says the case
  (`test_an_imported_book_is_added_finished_and_nothing_is_analyzed`).
- Cover the nominal case, invalid input, the empty case and a transient AI error.
- Use plain `assert` and the fakes of the tests (`analysis_fakes.py`, `chat_fakes.py`, `llm_fakes.py`). Async code runs with
  `asyncio.run`.
- A check that a test really guards something: change the code on purpose (a *mutation*), and see the test fail.

## Reproduce the CI on Linux

The CI runs on Ubuntu, and Linux has case-sensitive paths that Windows does not. If a test passes on your machine and fails in the CI,
run the same thing in a container, from a clean export of the committed files:

```bash
git archive HEAD | (mkdir -p /tmp/ci && tar -x -C /tmp/ci)
docker run --rm -e CI=true -v /tmp/ci:/src -w /src/backend ghcr.io/astral-sh/uv:0.13.9-python3.12-bookworm \
  bash -c "uv sync --locked && uv run playwright install --with-deps chromium && uv run pytest"
```

## Other checks of the CI

- **Dependency licenses**: from `backend/`, `uv run python ../.github/scripts/check-licenses.py` fails if a package shipped with the
  application (development tools left out) has a license that is not permissive.
- **Docker image**: `docker build .` must succeed, and the image must start on a data folder written by an earlier version (the CI
  writes a book with the oldest kind of address in a volume owned by the user of the .NET images, then opens the library and the book).

## Windows notes

- The browser tests close the application server, the fake language model and the browser at the end of each test. Warnings
  of the Playwright harness stay ignored for the browser tests only (the other tests still fail on any warning).
- A server started with `uv run livingpaper` keeps the port 8080: stop it before starting another one.
