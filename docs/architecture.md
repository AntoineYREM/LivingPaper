# Architecture

LivingPaper is a **modular monolith** in the style of **ports and adapters** (hexagonal), in one Python package, `livingpaper`
(`backend/src/livingpaper`). The business rules know nothing of the web, the files or the AI provider; those are adapters,
plugged in at one place. How this version compares with the .NET one (up to 0.8.0): [python-backend.md](python-backend.md).
`MODE` chooses **personal** (the default, no sign-in) or **platform** (the online site). Production deployment is not done.

```text
                        ┌────────────────────────────────────────────┐
   browser ───────────► │ web                                        │
                        │ FastAPI routes (pages/), Jinja2 templates, │
                        │ composition root (app.py), analysis worker │
                        └───────┬───────────────┬────────────────────┘
                                │ uses          │ plugs in
                                ▼               ▼
              ┌────────────────────────┐   ┌─────────────────────────────┐
              │ application            │   │ infrastructure              │
              │ use cases (BookService,│◄──│ LangChain models (OpenAI-   │
              │ BookAnalyzer and       │   │ compatible), EPUB/PDF,      │
              │ CharacterChat: LangGraph│   │ Fernet, Langfuse            │
              │ graphs) and the PORTS  │   ├─────────────────────────────┤
              │ (ChatModel,            │◄──│ persistence                 │
              │ BookRepository…)       │   │ JSON files, atomic writes,  │
              └───────────┬────────────┘   │ prompts, examples, SQLite   │
                          │ uses           └──────────────┬──────────────┘
                          ▼                               │ uses
              ┌───────────────────────┐                   │
              │ domain                │◄──────────────────┘
              │ Book, Character, rules│
              │ no dependency         │
              └───────────────────────┘
```

## The rule of dependencies

| Package | May import |
|---|---|
| `domain` | nothing of the application, no third-party package |
| `application` | `domain` (and LangGraph and LangChain's message types, never a web framework) |
| `infrastructure`, `persistence` | `application`, `domain` |
| `web`, `evals` | all of them (composition only) |

`tests/test_architecture.py` reads the imports of every module and fails if a package imports a layer it must not. Templates
contain no data access: a route calls the application layer.

## Ports and their adapters

A port is a `typing.Protocol` of `application`; an adapter is any class with the same methods.

| Port (in `application`) | Adapter | Where |
|---|---|---|
| `ChatModel`, `ConversationModel`, `ChatModelFactory`, `ConversationModelFactory` | `LangChainChatModel` (`ChatOpenAI`: whole replies, streaming, a search tool), behind `RetryingChatModel` (3 retries, growing delays) | infrastructure |
| `EmbeddingModel`, `EmbeddingModelFactory` | `LangChainEmbeddingModel` (`OpenAIEmbeddings`, the texts themselves, answer checked) | infrastructure |
| `ModelCatalog`, `ConnectionTester` | The list of models of a provider (`GET /models`, no redirect followed), a real call to try a model | infrastructure |
| `BookTextExtractor` | Reads the text of an EPUB (defusedxml) or a PDF (pdfminer.six), checked on content, with bounds | infrastructure |
| `SecretProtector` | Encrypts API keys with Fernet (`cryptography`), its key in `data/keys/settings.fernet.key` | infrastructure |
| `Tracing` | `LangfuseTracing`: the LangChain callback of Langfuse, with the content masked unless asked; `NoTracing` when off | infrastructure |
| `BookRepository`, `BookTextStore` | One JSON file per book, the text of a book until its analysis ends | persistence |
| `AnalysisSteps` | The LangGraph checkpointer in `data/analysis.db` (SQLite) | persistence |
| `SettingsRepository`, `PromptProvider` | `data/settings.json` (providers, kept models, choices), `data/prompts.json` | persistence |
| `PassageIndex` | The passages of the books and their vectors in `data/rag.db` (SQLite and the sqlite-vec extension) | persistence |
| `ExampleCatalog`, `BookArchive` | `examples/*.json`, export and import of a book | persistence |
| `AdminStore`, `PasswordHasher` | The admin account, recovery codes, sessions and sign-in locks in the database (`SqlAdminStore`); Argon2id hashes (`Argon2Passwords`) | persistence, infrastructure |
| `OfferStore` | The public offer of platform mode: chat models, books offered, featured characters (`SqlOfferStore`) | persistence |
| `ConversationStore` | The stored conversations of platform mode: visitor, book, character, messages, dates, summary (`SqlConversationStore`) | persistence |
| `BudgetStore`, `Turnstile`, `IpHasher` | Cost lines, budgets and the rate limit (`SqlCostStore`); Turnstile checked with Cloudflare; IP addresses as HMAC | persistence, infrastructure |
| `Moderator`, `AlertStore` | OpenAI moderation (`POST /v1/moderations`, no redirect, timeout); kill switch alerts in the database | infrastructure, persistence |
| `EmailSender`, `LinkTokenStore`, `MailTexts` | SMTP (`SmtpMailer`, TLS, timeout); hashed single-use link tokens (`SqlLinkTokens`); the translation files | infrastructure, persistence, web |
| `TeacherStore` | Teacher requests, accounts and sessions (`SqlTeacherStore`) | persistence |
| `ClassStore` | The classes of teachers, their books and codes (`SqlClassStore`) | persistence |
| `StudentStore` | Students, their sessions and entry locks (`SqlStudentStore`) | persistence |
| `Clock` | `SystemClock`; the tests of the 12-hour session replace it | application |
| `AnalysisQueue` | `AnalysisWorker`, started with the application: one book at a time | web |

Every port is faked in the tests: **no test calls a real AI provider.**

## The main flows

- **Add a book**: the route checks the file by content and size before reading it, `BookService` reads the text at once (so a
  problem shows immediately), saves the book as *Waiting* and hands it to the queue.
- **Analysis** (background, `BookAnalyzer`): a LangGraph graph. Read the book in parts (several at once, `Send`), noting the
  characters and the scenes of each part; merge the characters into the 10 most important; write one profile per character, a
  short summary, the story of the whole book scene by scene (which the characters know when they chat) and, from it, a short
  summary of the plot, then the scenery of the book (what its pages are drawn with; its failure never stops the analysis). The state is kept after each step (`AsyncSqliteSaver`), so a failure resumes where it stopped. With a model
  for vectorization, the parts are read as numbered passages (`PassageCutter`), the passages are saved with their scenes
  (`PassageIndex`) and turned into vectors (`BookIndexer`, `EmbeddingModel`). The same queue indexes a book again when its page asks.
  At the end the stored text is deleted.
- **Chat** (`CharacterChat`): the browser sends the conversation, the server checks it and runs a small
  LangGraph graph: search the passages, then stream the reply back as NDJSON. The prompt is built from the saved sheet and the
  story of the book (`chat.story`). For an indexed book, `PassageRetriever` vectorizes the recent messages and the last one (or a
  query the chat model writes, `RAG_QUERY_MODE=rewrite`) and takes the closest passages, which replace the story
  (`chat.passages`, with the short plot); with `RAG_QUERY_MODE=tool`, the chat model gets a tool and searches when it needs to. Any
  failure falls back, with a notice. In personal mode nothing is stored. In platform mode a visitor chats with the model chosen
  for the public (`OfferService.public_chat_provider`), never with the chat model of the settings page; with no public model the
  chat is off. Each visitor message and reply are stored (`ConversationService`); the owner can reopen the conversation
  (`?conversation=` on the chat page) and continue it. Another visitor cannot read or write it.
  The cost of the call is stored (PAPER-147); a spent budget or rate limit answers with a calm message in the chat.
  In platform mode the visitor message is judged first (`Moderator`, PAPER-148): a blocking category closes the conversation,
  stores an alert, and the character does not answer. A stored conversation judges only the new message; a history that is
  not stored yet is judged in one call. The judgement is free. A failed call lets the message through.
- **Public offer** (`OfferService`, PAPER-145): the admin chooses the chat models, the books offered to the public and to
  classes, and the 3 featured characters. A visitor sees only the books offered to the public; any other book answers 404.
- **Classes** (`ClassService`, `ClassChat`, PAPER-153): a teacher owns classes with a unique code and books checked against
  the offer. `ClassChat.state` says whether the chat of a class is on before a student message (PAPER-154). Class costs carry
  a class id and stay out of the site and visitor budgets.
- **Students** (`StudentService`, PAPER-154): a name in a class with a 4-digit code, a session that ends with the browser,
  conversations owned by the student, and deletion 1 year after the last message. A student is not a visitor.
- **Teacher dashboard** (`SummaryService`, PAPER-155): a teacher reads the conversations of their students, asks a summary
  (one AI call on that click, kept with the conversation), sees kill switch alerts of their classes, and deletes a
  conversation or all of a student's. The cost of a summary counts in the class budget.
- **Deletions** (`removal.py`, PAPER-162): a class goes with its students, conversations and alerts; the account of a teacher with its
  classes. The cost lines stay, without any text.
- **A teacher tries a book** (PAPER-166): `?class=<id>` on the pages of a book, checked against the classes of the teacher
  (`web/visitor.py`). The reply uses the model, moderation and budget of the class; no conversation and no alert is stored.
- **Texts in the language of the reader** (`BookTranslator`, PAPER-164): `translations` in the file of a book, optional, holds the
  summary and the short descriptions, written once by the analysis model on a click.
- **The look of a book** (`domain/scenery.py`, PAPER-168): `scenery` in the file of a book, optional, names the pieces of its landscape
  and, for each character, a palette, clothes, a role and first words by language. It is untrusted like the rest of the file: only the
  words of the kits are kept, and a wrong detail never refuses a book. `web/drawings.py` gives it to the pages as data attributes and
  `static/js/drawings.js` draws it in the browser. A book without one gets a simple scenery computed from its id.
- **Passages that travel** (PAPER-88): the file of an export or of an example also holds the passages and vectors
  (`passageIndex`; the books of the library keep theirs in `rag.db`). Vectors that come with a file are kept as not checked, and
  `BookIndexer` verifies them with one passage before the chat may use them. The same queue indexes books, indexes examples (apart,
  by `BookShelf`) and checks vectors.
- **Export / import**: a book is a JSON file with a `schemaVersion` (4 added the summary of the plot, `plotSummary`; 3 the readable
  addresses, see decision 0008; 2 added the story of the book, `storySummary`; versions 1 to 3 are still read); an import is
  validated like any untrusted input.

## Where the data lives

Everything is in the `data/` directory (the `/data` volume in Docker): `books/`, `uploads/` (the text of a book until its analysis
ends), `settings.json`, `keys/`, `prompts.json`, `analysis.db` (the steps of the analyses under way), `livingpaper.db` (the database, below)
and `rag.db` once passages of books are kept. The shipped examples are in `examples/`. See [ADR 0001](decisions/0001-json-files-instead-of-a-database.md).

### The database

The books stay JSON files. The data of platform mode (accounts, conversations, costs, classes) goes into a database,
reached with **SQLAlchemy** (2.x, typed) from `persistence` only:

- **Personal mode** (the default): a SQLite file, `data/livingpaper.db`, made by itself at the first start. Nothing to install.
- **The online site**: SQL Server, given by `DATABASE_URL` (`mssql+pymssql://user:password@host:1433/livingpaper`), through the
  **pymssql** driver: FreeTDS is inside its wheels (amd64, arm64, Windows), so neither the computer nor the Docker image needs
  Microsoft's ODBC driver, whose license is proprietary (it is what pyodbc and Microsoft's mssql-python use). pymssql is LGPL-2.1.
  The database itself must exist (an empty one); the application makes its tables.

Its tables are made and changed by the **Alembic** migrations of `persistence/migrations/versions/`, run at each start before the
application serves a page (`migrate`, in the lifespan of `web/app.py`): a database that cannot be reached or migrated stops the
start. The first migration only makes `schema_info`, which says which application owns the database. The second adds the
admin account, its recovery codes, its sessions and the sign-in locks (PAPER-144). The third adds the public offer:
the chat models of the public and of classes, the books offered, and the 3 featured characters (PAPER-145). The fourth adds
the stored conversations of visitors and their messages (PAPER-146); costs of PAPER-147 do not live on those rows, so
deleting a conversation does not delete a cost. The fifth (`0005`) adds the cost lines, the budgets, the rate hits and the
IP hashes (PAPER-147). The seventh (`0007`, down from `0005`) adds the blocked flag of a conversation and the kill switch
alerts (PAPER-148). The eighth (`0008`, down from `0007`) holds the hashed single-use e-mail link tokens (PAPER-151). The ninth
(`0009`, down from `0008`) holds teacher requests, teacher accounts and teacher sessions (PAPER-152). The tenth
(`0010`, down from `0009`) holds the classes of teachers, their books, and a class id on cost lines (PAPER-153). The eleventh
(`0011`, down from `0010`) holds students, their sessions, entry locks, and the student of a conversation (PAPER-154). The twelfth
(`0012`, down from `0011`) holds the summary of a conversation (PAPER-155). The thirteenth (`0013`) dates the locks, so old
ones can be deleted, and adds the indexes of the budgets. The fourteenth (`0014`) dates when the admin and the teacher handled an
alert (PAPER-163). A new migration is a file
`000N_what.py` with `revision = "000N"` and `down_revision` the one before; `uv run alembic revision --rev-id 000N -m "what"` from
`backend/` writes its skeleton (`alembic.ini`). Every migration has a `downgrade`. The tests of `tests/persistence/test_database.py` and
`test_sql_stores.py` run on SQLite,
and in CI on a SQL Server container too (`TEST_DATABASE_URL`). `data/rag.db` and `data/analysis.db` are SQLite files of their own,
left out of this database.

## Decisions

The reasons behind the choices that shape the project are in [docs/decisions](decisions/README.md); the move to Python is
[ADR 0013](decisions/0013-move-to-python.md).
