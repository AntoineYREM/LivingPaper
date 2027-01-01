# How to run LivingPaper

Two ways: **Docker** (nothing to install but Docker) or **from source** (to work on the code).

> **In personal mode, LivingPaper has no sign-in.** Anyone who can reach it can use the API keys you save in it. Run it on your
> own computer or home network. Do not expose it to the Internet without a reverse proxy that requires a sign-in. Platform mode
> (`MODE=platform`) is for the online site and asks the admin to sign in.

## With Docker

You need Docker with Compose.

```bash
git clone https://github.com/AntoineYREM/LivingPaper.git
cd LivingPaper
docker compose up --build
```

Open <http://localhost:8080>. The first start builds the image (a few minutes), the next ones take seconds.

- **Your data** (books, settings, encrypted keys, prompts) is in the Docker volume `livingpaper-data`, mounted on `/data`. It
  survives `docker compose down` and rebuilds. **`docker compose down -v` deletes it.**
- **The port** is published on `127.0.0.1` only, so only your computer can reach it. To open it to your network, change the line
  in `docker-compose.yml` to `"8080:8080"`, knowing the warning above.
- **The container does not run as root.** The image holds no key, no book and no setting.
- **Update**: `git pull`, then `docker compose up --build -d`. Your volume is kept, and new default prompts are added to your
  `prompts.json`, and a prompt you never edited is replaced by its improved default. A prompt you edited is left as it is.
- **Back up** the volume, keys included: without `/data/keys` the saved API keys cannot be read again.

### Without building: the published image

Each release publishes an image (amd64 and arm64) to GitHub Container Registry, tagged `0.9.0`, `0.9` and `latest`. Save this as
`docker-compose.yml` in an empty folder, next to nothing else:

```yaml
services:
  livingpaper:
    image: ghcr.io/antoineyrem/livingpaper:latest
    restart: unless-stopped
    ports:
      - "127.0.0.1:8080:8080"
    volumes:
      - livingpaper-data:/data
    extra_hosts:
      - "host.docker.internal:host-gateway"

volumes:
  livingpaper-data:
```

Then `docker compose up -d`. To update, `docker compose pull && docker compose up -d`. Pin a version (`:0.9.0`) rather than
`latest` if you want updates only when you decide. The same warning about the port applies.

```bash
# copy the volume to a folder of this computer
docker run --rm -v livingpaper_livingpaper-data:/data -v "$PWD":/backup alpine tar czf /backup/livingpaper-data.tgz -C /data .
```

(The volume is named after the folder that holds `docker-compose.yml`: `docker volume ls` shows the exact name.)

## From source

You need [uv](https://docs.astral.sh/uv/) (it installs Python 3.12 itself if needed).

```bash
cd backend
uv sync
ENVIRONMENT=development uv run livingpaper
```

It listens on <http://127.0.0.1:8080> (`HOST` and `PORT` change it) and keeps its data in `./data`, relative to the folder you run
the command from (`backend/data` here; the folder is ignored by git). Set `DATA_DIRECTORY` to put it elsewhere. With
`ENVIRONMENT=development` it reads your `.env` too, and restarts when the code changes.

### Coming from 0.8.0 or earlier (.NET)

Up to 0.8.0 the server was written in .NET; since 0.9.0 it is written in Python. The data folder is the same and is used as it is:
books, examples, prompts, passages and settings are kept, and the Docker image runs as the same user, so an existing volume stays
writable. Two things change:

- **Enter the keys of your providers again.** The .NET version encrypted them with ASP.NET Data Protection, which Python cannot
  read. The settings page shows those providers with a key that cannot be read: replace the key, nothing else is lost. The Python
  version keeps its key in `keys/settings.fernet.key`.
- **An analysis left unfinished by 0.8.0 starts over**: its steps were kept in a format the Python version does not read.

To go back to 0.8.0, run the image `ghcr.io/antoineyrem/livingpaper:0.8.0` on the same volume (or check out the tag `v0.8.0`).
Your books are read again; the keys saved by the Python version cannot be read by 0.8.0, so enter them again there too.

## Platform mode

Personal mode stays the default: no sign-in. For the online site, set `MODE=platform`, start the application once so the
database is migrated, then create the admin (from `backend/`, or in the container):

```bash
MODE=platform uv run livingpaper create-admin
```

Without SMTP settings the site still starts, and the log says once that e-mails are off. Personal mode needs no SMTP setting.

The command asks for the e-mail and the password, then shows a QR code and the TOTP secret **once**, with recovery codes.
Scan the QR code with an authenticator app. A second e-mail is refused; the same e-mail resets the password and ends every
open admin session. Sign in at
`/sign-in` with the e-mail, the password and a 6-digit code (or a recovery code). The session lasts 12 hours.

The admin lands on the dashboard (`/admin`), which lists what is left to do and links to every page. Steps after the first
sign-in:

1. Open **Settings**, connect a provider and keep a chat model. Connect an **OpenAI** provider: its key is used for
   moderation. Without it, visitor and student chat is off and the dashboard shows a warning.
2. Open **Public offer** (`/admin/offer`): choose the chat model for the public and the one for classes, offer books (only
   public-domain books and public-domain translations), and pick the 3 featured characters.
3. Open **Budgets** (`/admin/budgets`): set the prices of the models if the list did not give them, the daily amounts
   (1 USD for the site, 0.05 USD per visitor), the rate limit (60 messages an hour per IP), the class amounts (2 USD per
   class and 20 USD for all classes per month) and the limits (10 classes per teacher, 40 students per class).
4. Read **Spending** (`/admin/spending`), **Conversations** (`/admin/conversations`) and **Alerts** (`/admin/alerts`).
5. Approve or refuse teacher requests at `/admin/teacher-requests`. Manage teachers at `/admin/teachers` (disable, enable,
   send a password reset, delete the account with its classes).

A visitor who is not signed in sees the featured characters and offered books on the home page and can chat without a key.
With no model chosen for the public, the chat is not available. Visitor conversations are stored; a line under the public
chat says they are kept and may be read by the admin. A model without a price cannot be chosen for the public or for
classes. When a budget is spent, the chat says that the characters are resting for today; the rest of the site keeps
working. One reply at a time is written for a visitor, and a few at a time for one IP address. Turnstile is on only when
both `TURNSTILE_SITE_KEY` and `TURNSTILE_SECRET_KEY` are set. A seriously harmful message closes the conversation. Each
new alert also mails the admin, without the message text.

A teacher asks for an account at `/teacher-request` ("I am a teacher" on the home page). The admin approves or refuses
at `/admin/teacher-requests`, and manages accounts at `/admin/teachers`. Approval sends an invitation; the teacher sets a
password, then signs in at `/sign-in`, the same page as the admin. Forgotten password is `/teacher/forgot-password`. A signed-in teacher
creates classes on `/teacher`: name, books offered to classes, and the tick that the students were informed. The class
code is shown there. The teacher can edit, close, reopen, delete, and ask for a new code on the settings
page of the class, print the codes as slips to cut, and try a book from the class page: the try counts in the class budget
and is not kept. Class budgets (2 USD per class and
20 USD for all classes per month) and the limits are edited on **Budgets**; **Spending** shows each class. The privacy
page is `/privacy`. A student joins at the **Class** tab with the class code and a first name plus initial, then keeps
the 4-digit code. A signed-in student sees only the books of the class and their own conversations. The teacher lists
students and codes on the class page, sees who is online, opens a student's conversations, asks a summary, and deletes
a conversation or all of a student's. Kill switch alerts of their classes appear at the top of `/teacher` and of the
class page until they are marked as handled. A signed-in teacher stays a visitor for the public chat: the public model, the
budgets, the rate limit, Turnstile and moderation still apply.

## Configuration

Everything is optional. Set these as environment variables (in Docker, under `environment:` in `docker-compose.yml`).

| Variable | Default | Meaning |
|---|---|---|
| `DATA_DIRECTORY` | `./data` (`/data` in Docker) | Where books, settings, keys and prompts are kept |
| `HOST` | `127.0.0.1` (`0.0.0.0` in the Docker image) | Address the server listens on |
| `PORT` | `8080` | Port the server listens on |
| `ENVIRONMENT` | `production` | `development` reads `.env` and restarts when the code changes |
| `MODE` | `personal` | `personal`: no sign-in, as today. `platform`: the online site; the admin is created by `livingpaper create-admin` |
| `DATABASE_URL` | empty: `livingpaper.db` in the data directory | The database of the accounts, conversations and costs. Empty in personal mode: a SQLite file made by itself. The online site gives its SQL Server, see below. Never written in the log with its password |
| `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET_KEY` | empty | Cloudflare Turnstile, platform mode. Both keys, or no check. The secret is never sent to the browser |
| `SMTP_HOST` | `smtp-relay.brevo.com` when the other SMTP settings are set | The SMTP server of platform e-mails. Any server works. TLS is required |
| `SMTP_PORT` | `587` | `587` uses STARTTLS; `465` uses TLS from the first byte |
| `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` | empty | The SMTP login, its password (never logged) and the sender address. All three, with `PUBLIC_URL`, turn e-mails on |
| `SMTP_TIMEOUT` | `15` | Seconds to wait for the SMTP server |
| `PUBLIC_URL` | empty | The public address of the site (`https://…`). The links in the e-mails are built from it, never from the Host header |
| `LANGUAGES` | `en,fr` | Languages of the interface, separated by commas. English is always offered; the language switch is only shown when there are two or more (`en` alone hides it) |
| `EXAMPLES_DIRECTORY` | `examples` next to the application | Where the example books are read from |
| `ANALYSIS_PAGES_PER_PART` | `40` | Pages per part when a book is analyzed; lower it for a model with a small context window |
| `ANALYSIS_PARALLEL_CALLS` | `3` | Parts read at the same time; use `1` for a small local server or strict rate limits |
| `RAG_QUERY_MODE` | `recent` | For a book indexed with a model for vectorization: how the chat searches its passages. `recent`: two searches, your message with the three before it for one passage, and your message alone for the others; `rewrite`: the chat model writes the search first (one more call a message: slower, and it costs more); `last`: your message alone; `tool`: the chat model gets a tool to search the passages and calls it when it needs to; a model that cannot use tools gets the passages of `recent` |
| `RAG_PASSAGES` | `4` | How many passages the character gets with each message, from 1 to 10. Each one makes the prompt about 450 to 500 tokens longer |
| `RAG_RERANK` | empty | `jev`: the decision model Jev sorts the passages found and the character gets 2 of them (see the README). Needs a provider connected at the OpenRouter address; `RAG_PASSAGES` then counts only when Jev cannot answer |
| `LOG_LEVEL` | `INFO` | What the application writes in its log: `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL`. Never a text of a book, a chat message or a key |
| `LANGFUSE_BASE_URL` | none | Address of your Langfuse (`http://localhost:3000`). Required once the two keys are set; there is no default, so nothing is sent to the cloud by surprise |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | empty | Keys of a Langfuse project. Tracing is **off** while they are empty; setting only one stops the application at start |
| `LANGFUSE_CAPTURE_CONTENT` | `false` | `true` also records the prompts and replies, which hold the text of your books and chats (see [reference](reference.md#traces-of-the-model-calls-langfuse)) |

A value that is not valid stops the application at start with a message that names the variable.

### The database on SQL Server (the online site)

In personal mode there is nothing to do: the database is the file `livingpaper.db` of the data directory. For the online site, on
an existing SQL Server:

1. Create an **empty database** and a login that owns it, for example in SQL Server Management Studio:
   `CREATE DATABASE livingpaper;` then a SQL login with the `db_owner` role on that database.
2. Give its address to the application, with the `pymssql` driver (nothing else to install, also in Docker):
   `DATABASE_URL=mssql+pymssql://livingpaper:<password>@<server>:1433/livingpaper`. A password with `@`, `:` or `/` must be written
   with `%40`, `%3A` and `%2F`.
3. Start the application: it makes its tables (and changes them after each update) before it serves a page. If the server cannot
   be reached within 15 seconds, the start fails with the reason in the log.

For local development you can copy `.env.example` to `.env` (never committed). With `ENVIRONMENT=development` the
application reads it (in the current folder or a parent one); a variable already set in your terminal wins over the file. Outside
development it is ignored (Docker Compose reads it on its own). The application does not need it: your models are added in the
**Settings** page.

## Add a language model

Open **Settings**, choose a provider (**OpenRouter**, **OpenAI**, **Ollama** or **Other**), give its key (and its address
for a server of your own), then press **Connect and see the models**: the application asks the provider for its list of
models, which also checks the key. Search the list and press **Keep** on the models you want. On the settings page, **Who
does what** says which model analyzes books (it needs a context of 64,000 tokens or more) and which one chats (8,192 or
more). Under **Providers**, you remove a model, replace a key or delete a provider.

A third use, **Vectorization**, is optional and set to None. It takes an embedding model, which turns text into
vectors; the model is tried when you choose it. Prefer a **multilingual** one, so that a question in your language finds the
passages of a book in another: `bge-m3` is the one measured here (`ollama pull bge-m3`, or `baai/bge-m3` on OpenRouter),
and the examples come with its vectors, which are reused when your model has that very name. With it, the analysis of a
book keeps its passages and turns them into vectors (about a minute and a half for a long novel with `bge-m3` on a 4 GB
graphics card). The chat then gives the character the passages that answer your message in place of the whole story.

**A local model for the chat needs a context of at least 8,192 tokens** with passages. Some servers start with less (Ollama
uses 4,096 on a 4 GB graphics card): set `OLLAMA_CONTEXT_LENGTH=8192` for Ollama.

A model you keep **fills the uses that are empty**: analysis and chat, or vectorization alone for an embedding model.
A model whose kind the provider does not say is tried once to know which; this can take a minute or two with a slow local
model. A choice already made is never replaced.

If the provider has no list of models (some local servers), its page says so and asks you to type the model name; it is
then tested with a short request (a chat, else a vectorization) before it is kept.

| Provider | Base URL | Key |
|---|---|---|
| OpenRouter | `https://openrouter.ai/api/v1` (filled in) | yours |
| OpenAI | `https://api.openai.com/v1` (filled in) | yours |
| A model on this computer (Ollama) | `http://host.docker.internal:11434/v1` from Docker, `http://localhost:11434/v1` from source | any text, or empty |
| A model on this computer (LM Studio) | `http://host.docker.internal:1234/v1` from Docker, `http://localhost:1234/v1` from source | any text, or empty |

From Docker, `localhost` is the container itself: use `host.docker.internal` to reach a server on your computer (`docker-compose.yml`
makes this name work on Linux too). The server must listen on an address the container can reach (for Ollama on Linux, set
`OLLAMA_HOST=0.0.0.0`).

A local model must be able to follow the instructions of the prompts and to answer in JSON for the analysis. A very small model
often cannot: if the analysis fails with "unreadable replies", try a larger one.

## If something goes wrong

- **The page does not open**: `docker compose ps` should show the service as *healthy*; `docker compose logs` shows why not.
- **A book stays "Interrupted"**: open it and press **Retry**; the steps already done are not paid twice.
- **An error names `prompts.json`**: the file you edited is not valid. Fix it, or delete it and restart to get the defaults back.
- **The saved models say their key cannot be read**: the `keys/` folder of the data directory was lost. Add the models again.
