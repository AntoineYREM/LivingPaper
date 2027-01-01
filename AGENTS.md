# LivingPaper

> Chat with the characters of your books.

LivingPaper is an open-source web app. The user adds a book (EPUB or PDF), an AI reads it and extracts the main
characters with a personality profile, then the user can **chat with a character** as if texting them.

The user brings their own OpenAI API key. Single-user, self-hosted, no accounts: this is the **personal mode**, the default.
**Platform mode** (`MODE=platform`) is for the owner's online site, with accounts (epic PAPER-141, specification
`docs/specs/platform.md`). The current version number stays; 1.0.0 is not set.

This file is for AI coding agents (and humans) working on the repository. Keep it short, factual and free of
personal data, secrets or private URLs.

## Status

Docs for humans: `README.md`, `docs/how-to-run.md`, `docs/how-to-test.md`, `docs/architecture.md` and the
decision records in `docs/decisions/`.

Since 0.9.0 the server is written in **Python** (epic PAPER-116, decision record 0013); the versions up to 0.8.0 were .NET.
How the Python version is built, compared with the .NET one: `docs/python-backend.md`.

## V0 scope

- Settings page: the user connects **providers** (any OpenAI-compatible API) and keeps **models** from them. A provider is
  connected from a preset (OpenRouter, OpenAI, Ollama, or any server; only tested providers are named): asking its list
  (`GET /models`) proves the key, which is encrypted at rest and never sent back to the browser; it can be replaced, and
  deleting the provider deletes it with its models. The page of a provider searches its list (name, use, context, price,
  when the provider gives them; models too small to be used are hidden) and keeps models. A provider with no list lets the
  user type a model name, tried with a real call before it is kept.
  The same settings page says which kept model does what: book analysis, chat and, optionally (None by default),
  vectorization with an embedding model, tried when chosen. Each use needs a minimum context (64,000, 8,192 and 2,000
  tokens); an unknown context is never refused. A kept model fills the uses that have none: analysis and chat, or
  vectorization alone for an embedding model (a model of unknown kind is tried to know which, see `docs/specs/rag.md`).
  A removed model that was chosen leaves its use empty, and analysis/chat stay disabled until another is chosen.
- Books and analyses are stored as JSON files: easy to export and import.
- Add a book (EPUB or PDF) and delete a book. The book file is deleted after a successful analysis, so
  re-analyzing (other LLM, edited prompt) means uploading the book again and ticking "Replace".
- Background analysis: book summary (era, place, tone), the story of the whole book scene by scene (800 to 3,000 words
  according to the length of the book, with who is present in each scene), a short summary of its plot (300 to 500 words) and
  the 10 most important characters, each with a name, a short description and a personality profile (200 to 400 words). The
  characters know the whole story when they chat. With a model for vectorization, the passages of the book are kept with their
  scenes and turned into vectors; the page of the book shows their state, with retry and re-index (see `docs/specs/rag.md`).
  Exports and examples carry the passages and vectors (30 MB at most, with a copyright warning); imported vectors are used only
  after a check with one passage, and an example is indexed on demand.
- "My library" page (books the user analyzed) and "Examples" page (read-only, public-domain books shipped
  already analyzed: they can be read without a key, chatting with their characters needs an LLM chosen for the chat).
- **Platform mode** (`MODE=platform`, PAPER-144 to PAPER-148): the admin signs in, lands on a dashboard (`/admin`), then on **Public offer** (`/admin/offer`) chooses
  the chat model for the public and for classes, which finished books are offered (only public-domain books and translations),
  and the 3 featured characters. A visitor with no session lands on a choice of those characters (one click sends a question and opens the chat)
  and the other offered books, with a Class tab and a Sign in link (one page for the admin and the teachers); "My library" and the settings are hidden. Visitors chat with the model for
  the public only, within a daily budget (1 USD for the site, 0.05 USD per visitor), a rate limit, one reply at a time per
  visitor and, when Turnstile is configured, a check before the first message. The cost of each call is stored without the
  text. A model without a price
  cannot be the model for the public or for classes. A book not offered answers 404. Each visitor message is judged by OpenAI
  moderation (PAPER-148) before the character answers; a seriously harmful message closes the conversation and stores an alert
  (`/admin/alerts`). Without an OpenAI provider on the settings page, visitor chat is off. Personal mode is unchanged: `/` stays "My library".
- Chat with a character: first person, short SMS-like replies, streamed. The default chat prompt asks the character to stay
  appropriate for a young audience. In personal mode conversations are not stored. In
  platform mode a visitor conversation is stored (visitor id, book, character, messages, dates) and the admin can read and
  delete it; a line under the chat says so. For a book indexed
  with the chosen model for vectorization, the passages that answer the message replace the story, with fallbacks and a short
  notice (see `docs/specs/rag.md`). `RAG_QUERY_MODE=tool` gives the chat model a tool to search the passages itself. `RAG_RERANK=jev`
  (off by default) lets the decision model Jev sort the passages found, and 2 are given (decision record 0015).
- UI in **French and English** with a visible language switch (JSON translation files; English is the source and the fallback).
  The offered languages come from the configuration (`en,fr` by default; `en` alone hides the switch).

Two modes, chosen by `MODE` (epic PAPER-141, decision record 0014, specification `docs/specs/platform.md`). **Personal**
(the default): no sign-in, conversations not stored. **Platform**: one admin created by a command, signing in with a second
factor; visitors chat with the books the admin offers (public-domain only) without a key, from a home page of 3 featured
characters, within budgets (1 USD a day for the site, 0.05 USD a day per visitor, a rate limit and Turnstile); stored
conversations the admin can read; a safety rule in the chat prompt (every mode) and a kill switch (OpenAI moderation);
teachers, classes with a code, students with a first name and initial and a 4-digit code, and a teacher dashboard. New data
(accounts, conversations, costs) go to a database through SQLAlchemy and Alembic: a SQLite file by default, SQL Server when
`DATABASE_URL` is set. Books stay JSON files. PAPER-150 (production) is not done. Public visitor accounts are next.

**Out of scope** (planned for later or not planned): portraits, group image, video, in-app reading, OCR for scanned PDFs, saved
conversations in personal mode, a spoiler-free mode, a paid version.

## Stack and architecture

- **Backend:** Python 3.12, **FastAPI** (on Starlette and Uvicorn), **Pydantic** for the configuration, managed with **uv**. No
  database server: data is stored as **JSON files** in a `data/` directory (Docker volume), plus embedded SQLite files.
- **Frontend:** **Jinja2** templates rendered server-side, HTML/CSS and small vanilla JavaScript. The pages call the
  `application` layer directly. The chat streams replies as NDJSON over `fetch` (POST). Everything except the chat works
  without JavaScript.
- **Architecture:** hexagonal (ports and adapters), modular monolith, in the package `livingpaper` (`backend/src/livingpaper`).
  Ports are `typing.Protocol` classes of `application`.

  ```text
  backend/
    pyproject.toml, uv.lock     the project, its dependencies (each one with its reason) and the settings of the tools
    src/livingpaper/
      domain/          business rules, no dependency
      application/     use cases and ports (Protocols): the analysis and the chat as LangGraph graphs
      infrastructure/  adapters: LangChain models (OpenAI-compatible), EPUB/PDF parsing, encryption, Langfuse
      persistence/     JSON files, SQLite (passages, analysis checkpoints), prompts.default.json
      web/             FastAPI routes (pages/), Jinja2 templates, static/ (CSS, JS, fonts), translations/, composition root (app.py)
      evals/           console tool `livingpaper-evals`: evaluates the characters with an LLM judge (docs/evals.md)
    tests/             pytest, mirroring the package; tests/e2e drives a real browser
  examples/            the analyzed public-domain books shipped with the application
  evals/               questions, judge prompts and published runs of the evaluation tool
  ```

  Allowed dependencies: `application` -> `domain`; `infrastructure` and `persistence` -> `application` and `domain`;
  `web` and `evals` -> all layers (composition only). Nothing imports `web` or `evals`. `tests/test_architecture.py` checks it.
  Templates contain no data-access code.
- **Background work:** analysis starts automatically after upload (no cost confirmation step); the tokens used and the duration
  are shown at the end. It runs in a worker started with the application (`web/analysis_worker.py`), one book at a time, as a
  LangGraph graph whose state is kept after each step in `data/analysis.db` (LangGraph's SQLite checkpointer), so a failed or
  cut analysis resumes where it stopped. An analysis with no progress for 10 minutes is marked as interrupted and can be retried.
- **AI:** all AI calls go through ports in `application` (`ChatModel`, `ConversationModel` for the chat, `EmbeddingModel` for
  vectors), implemented with **LangChain** (`ChatOpenAI`, `OpenAIEmbeddings`) against the OpenAI-compatible API (Chat
  Completions, embeddings), so a provider with a compatible chat API works (OpenAI, local servers such as Ollama or LM Studio).
  Only providers that were tested are named in the interface and the docs.
  A provider is `{ id, name, baseUrl, apiKey }` and a kept model `{ id, providerId, model }` with what the list said of it;
  the application calls the two together. A list gives more than ids for some providers (OpenRouter, whose embedding
  models are listed apart at `/embeddings/models`). Transient failures are retried 3 times with growing delays. The ports are
  faked in tests. Optional tracing with Langfuse (`docs/langfuse.md`), off without its keys.
- **Data:** one JSON file per book (`data/books/{id}.json`, the id being the slug of the title: `cyrano-de-bergerac`) holding
  metadata, analysis status, book summary and characters, the story of the book and the short summary of its plot. The book text
  itself is never stored, except as the passages kept when a model for vectorization is chosen (below). Every file has a
  `schemaVersion` (4; versions 1 to 3 are still read). Writes are atomic (temp file then rename). Imported JSON is untrusted
  input: validate schema, sizes, text lengths, passages and vectors before accepting.
  Storage sits behind a port (`BookRepository`) so another backend can be added later. The databases are SQLite files: `data/rag.db`
  (with the sqlite-vec extension, behind `PassageIndex`): the passages of books and their vectors, optional, never the source of
  truth for a book (see `docs/specs/rag.md`); and `data/analysis.db`, the steps of the analyses under way.
- **Language of data:** everything the analysis writes into JSON (book summary, character descriptions,
  personality profiles) is in **English**, whatever the book's language, so files are portable and examples are
  shared. The chat prompt tells the LLM to answer the user **in the user's own language** (the language they write
  in). Prompts sent to the LLM are written in English. A book may also carry `translations` (summary and short descriptions, made
  once on a click, PAPER-164), shown in the language of the interface; the personality profiles stay in English.
- **Prompts:** no prompt is hard-coded. All prompts (read a part, merge characters, character profile, book
  summary, story of the book, passage ranges, plot summary, chat system prompt, chat story section, chat passages section, chat opening section,
  search query, search tool, connection test, teacher summary, book translation, book scenery,
  first words of the characters) live in `data/prompts.json`, which users can read and edit by
  hand. Defaults are versioned in the repository (`backend/src/livingpaper/persistence/prompts.default.json`) and copied in full
  to `data/` on first start. Prompts are re-read on every analysis and chat message (no restart needed). On update, missing keys
  are added, and a prompt that is still exactly an earlier shipped default (hash kept in `replaced_defaults.py`) is replaced by the
  new default; a prompt the user edited is never overwritten. Add the hash of the previous default when a default prompt changes.
  An invalid file is an explicit error, never a silent fallback to defaults. Variables use `{name}` placeholders documented in
  each prompt's `description`. The number of characters extracted (10) is the `{maxCharacters}` variable of the merge prompt:
  no UI setting.
- **Examples:** public-domain books already analyzed live in `examples/*.json` in the repository, read-only, in the
  same format as user exports. The three shipped ones hold the passages of their English text and `bge-m3` vectors; only
  public-domain books **and translations** may be shipped with passages.
- **Settings:** providers, kept models and choices live in `data/settings.json` (`schemaVersion` 2) with keys encrypted with
  Fernet (`cryptography`), the key in `data/keys/settings.fernet.key`. Keys saved by the .NET versions (ASP.NET Data Protection)
  cannot be read: the settings page asks for them again. A file of version 1 is converted when read, and copied to
  `settings.v1.json` at the first save; that copy is deleted once it holds a key the user removed. This file is never part of a
  book export.
- **Deployment:** multi-stage `Dockerfile` (uv builds the environment, the image runs Python only, as a user without rights) and
  `docker-compose.yml`. `docker compose up` must be enough to run the app, with no external service. GitHub Actions publishes a
  Docker image (amd64 and arm64) to GitHub Container Registry (GHCR) for each release, so users can run it without building;
  building from source stays possible for contributors.

## Commands

All from `backend/`, except Docker:

```bash
uv sync                                       # install Python 3.12 if needed, and the dependencies
uv run livingpaper                            # start it (http://127.0.0.1:8080); ENVIRONMENT=development reads .env
uv run livingpaper create-admin               # platform mode: create the one admin, or reset its password
uv run pytest                                 # run all tests (the browser tests install Chromium the first time)
uv run ruff check && uv run ruff format --check && uv run mypy   # style, layout, types (strict)
uv run python ../.github/scripts/check-licenses.py               # check the licenses of the dependencies
uv run livingpaper-evals run                  # evaluate the characters (docs/evals.md)
docker compose up --build                     # run the app in a container (http://localhost:8080), from the repository root
```

Configuration comes from environment variables. Copy `.env.example` to `.env` for local development; `.env` is
never committed. `MODE` is `personal` (the default) or `platform`. Platform e-mails use `SMTP_*` and `PUBLIC_URL` (PAPER-151);
without them the platform starts with e-mails off. Teacher accounts: a public request form, admin approval, invitation and
password, teacher sign-in without a second factor, forgotten password, and admin pages of requests and teachers. Classes: a
signed-in teacher creates up to 10 classes, chooses books offered to classes, gets a 6-character code, closes or reopens a
class and asks for a new code. Creating a class needs the tick "I informed my students", with a link to `/privacy`. Class
chat budgets are 2 USD per class and 20 USD for all classes per calendar month (Europe/Paris), editable by the admin with
the limits. A signed-in teacher stays a visitor for the public chat. Students: the Class tab takes the class code and a
first name with an initial. A new name gets a 4-digit code shown once; a known name asks for the code. The student session
cookie ends with the browser; the server also refuses a session older than 12 hours. Failed class codes and student codes
are counted per IP in a 15-minute window, and a success does not reset that count. A student sees only the books of their
class and their own conversations. The teacher lists students and codes, creates students in advance, and can give a new
code, rename or remove a student. Students and their conversations are deleted 1 year after the last message. Teacher
dashboard: the class page shows who is online and the last message time (Europe/Paris). The teacher reads a student's
conversations, asks a summary on a click (class model, cost in the class budget), sees kill switch alerts of their classes,
and deletes a conversation or all of a student's. An alert is marked as handled by the admin and by the teacher, each for
themselves. A teacher deletes a class, and the admin a teacher account, with all they hold except cost lines. A teacher tries
a book from a class (`?class=<id>`): class model, moderation and budget, nothing stored. Dates and amounts of the pages go
through the Jinja filters `paris`, `day` and `money`.

## Security rules

- Never commit passwords, API keys, connection strings or tokens.
- Provider API keys are encrypted at rest (Fernet), never logged, never returned to the
  browser, never included in book exports.
- LLM base URLs are user input and the server calls them (SSRF risk): accept only `http(s)` URLs, set timeouts,
  do not follow redirects blindly, and never echo upstream error bodies containing secrets. Private addresses
  (`localhost`, `192.168.x.x`, `host.docker.internal`) are **allowed** so local models (Ollama, LM Studio) work:
  the app is meant to be self-hosted by one person. Document in the README that it must not be exposed publicly
  without protection.
- Book text and chat messages are never written to logs.
- Validate everything coming from the user or an external service. Check uploaded file types by content, not
  only by extension, and enforce a size limit (20 MB). There is no page limit.
- Use the ORM or parameterized queries only; never concatenate user input into a query.
- Forms use antiforgery protection (a token in a cookie and in the form, checked on every POST: `web/csrf.py`).
- **Personal mode** (the default) has **no authentication**. Anyone who can reach the app can use the saved LLM keys. The
  README must warn that this mode is for personal use and must not be exposed to the Internet without a protecting reverse
  proxy. It must keep working with no sign-in and no external service.
- **Platform mode** has accounts, allowed by epic PAPER-141 (decision record 0014). Its rules are in `docs/specs/platform.md`:
  the first admin is created by a command, never by a web page; passwords hashed with Argon2; sessions on the server in
  `HttpOnly`, `Secure`, `SameSite=Lax` cookies; rate limits on sign-in, student codes and public forms; single-use, expiring
  e-mail links; each role sees only what the specification gives it. Do not add roles or accounts beyond that specification
  without a validated ticket.

## Code rules

- Test-driven development for any business logic or bug fix: write a failing test first, then the minimal code.
- Prefer simple, explicit code over premature abstraction. One responsibility per file, descriptive names.
- Comments only to explain a non-obvious decision or constraint.
- Do not add a dependency without documenting why.
- Do not widen the scope of a task without explicit agreement.

## Tests

- **pytest**, with `assert` and fakes written by hand (`tests/*_fakes.py`). Async code is tested with `asyncio.run`. Warnings are
  errors (`filterwarnings = error`).
- Test folders mirror the package and follow Arrange / Act / Assert.
- Web tests build an application per test with `create_app` and a temporary data directory, and call it with FastAPI's
  `TestClient`.
- Tests never call a real AI provider (fake servers on `httpx2.MockTransport`, or a fake HTTP server).
- The critical end-to-end scenarios run in a real browser with **Playwright for Python** against a fake LLM server, in CI
  (`tests/e2e`): add an LLM, add a book and analyze it, chat with a character, the settings, the pages on a phone, and in
  platform mode, on desktop and on a phone, the visitor home and budget, admin sign-in with TOTP, a teacher request, a
  class, a student who comes back with the code, and the dashboard with "online" and an alert in red. Fake mail only.
- Cover nominal cases, invalid input, empty results and transient AI errors.
- Run `uv run pytest` (and ruff and mypy) before declaring work done and report failures honestly.

## UI rules

- Visual identity: an **illustrated edition**, chosen by the owner (PAPER-168). Black text on white paper in one strong serif
  (Vollkorn), and large flat pictures of landscapes and characters, drawn in the browser by two kits (`js/landscapes.js`,
  `js/figures.js`, `js/scenes.js`, called by `js/drawings.js`) with the inks of a palette. Works on phone and desktop. Decisions and
  tokens live in `DESIGN.md`. A picture is decoration: the words of the page say everything.
- A book carries its `scenery` (`domain/scenery.py`): the pieces of its landscape, and for each character a palette, clothes, a role
  and first words by language. It only names pieces of the kits; unknown words are dropped, and a book without one gets a simple
  scenery. The model chooses it at the end of the analysis (`application/scenery_chooser.py`; a failure never fails the analysis),
  or on a click on the page of a book of the library. The words of the server and of the kits are the same lists (checked in `tests/e2e/test_drawings.py`).
- Use the `emil-design-eng` skill (https://github.com/emilkowalski/skills) for design and motion decisions when it is
  installed, and the Impeccable skill for critique and finishing. `PRODUCT.md` (what the product is for), `DESIGN.md`
  (the visual system) and `.impeccable/` (surface briefs, `design.json`) hold their context: read them before touching
  the interface. Colors, sizes and spaces live in `backend/src/livingpaper/web/static/css/tokens.css` only, and the inks of the 16 palettes in `palettes.css`; tests check contrast (AA) from both.
- `/design` shows every component with sample content. It exists in development only.
- Every form field has a visible label; keyboard navigation is preserved; errors are shown in the interface.
- Every user-facing string lives in JSON translation files (`web/translations/en.json`, `fr.json`: flat
  `key: text` pairs, `{name}` placeholders), loaded by a small localizer (`web/localization/`) with English as fallback.
  Never hard-code text in views or code. A test fails when a key is missing in a language. English is the source; French is
  offered too, and `fr.json` is kept up to date. Adding a language means copying `en.json`, translating
  it and adding the language to the configured list.
- No decorative animation; respect `prefers-reduced-motion`. The motions (an analysis at work on the page of a book, the
  dots of a reply on its way in the chat) are described in `DESIGN.md`; a test refuses any other.
- Support recent Chrome, Edge, Firefox and Safari.

## Workflow for agents

- **When in doubt, ask the user.** Never guess on a requirement, a design choice, a destructive action or an
  ambiguous instruction: stop and ask, then continue once answered. Several questions are welcome.
- Ask clarifying questions only when the request or this file does not settle a point. Present them as
  **multiple-choice questions with a recommended option**; use an open question only when the possible choices
  are not known. Group questions on the same topic, then restate the answers as decisions before changing code.
- Present a plan and wait for agreement before any significant change.
- Make small, coherent, easy-to-review changes. Run the relevant build or tests after each change.
- Never delete files or data, commit, push or deploy without explicit agreement.
- Keep README and docs in sync with the real behavior of the code.
- Git: one commit per ticket, message in English prefixed with the ticket key (e.g. `PAPER-2 Add solution
  skeleton`).

## Definition of done

1. The change answers the request without unnecessary scope.
2. Build and applicable tests pass.
3. The changed behavior has been verified.
4. Related documentation is up to date.
5. No secret was added to tracked files.

## Spoilers

Character profiles and the chat cover the **whole book** and may contain spoilers. The README says so. A
"spoiler-free up to chapter N" mode is a possible future feature, not part of V0.

## Versioning

Semantic Versioning (`0.1.0`, `0.3.0`, ...). `CHANGELOG.md` is updated with each change. Pushing a `v*` tag
publishes the Docker image to GHCR. The version number is shown in the page footer.

## Contributing

External contributions require signing the project's **Contributor License Agreement (CLA)**, which lets the
maintainer relicense the code (for example in a commercial edition). A bot asks for the signature on the first
pull request. Contributors keep ownership of their work. Changes are proposed by fork and pull request; CI must
pass. Contributors must read and understand any AI-assisted code they submit. Roadmap and open tasks are public
(`ROADMAP.md` and GitHub Issues).

## License

AGPL-3.0. Anyone hosting a modified version must publish their changes.
