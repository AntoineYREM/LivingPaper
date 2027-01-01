# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `RAG_RERANK=jev` (off by default): the decision model Jev sorts the passages found, and the character gets 2 instead of 4. On
  134 questions about the examples, the right passage is given more often and replies are graded higher, with a shorter prompt
  (see the README and decision record 0015).

### Changed

- New look, the illustrated edition (PAPER-168): one strong serif (Vollkorn) on white paper, pages in the ink of a palette, and
  pictures of landscapes and characters drawn in the browser by two kits of flat shapes, without any image file. A book carries its
  scenery in its JSON file (`scenery`: landscape, and for each character a palette, clothes, a role and first words in English and
  French). The field is optional, and older files are still read; the three examples have theirs.
- The home page of a visitor (PAPER-169, PAPER-174, PAPER-175): what the site is, and that an AI answers; three characters, each with its portrait, a line it says and a question that starts
  the conversation in one click; then all the books with their ten characters, and a form to enter a class.
- Illustrated pages (PAPER-169): the page of a book opens with its characters side by side in one
  landscape; the page of a character with its portrait, its role and its first words; the library, the examples and the home page of
  a student show the characters too.
- New chat page (PAPER-170, PAPER-173): a plain messaging page, with the character as a round portrait and in its own color. It speaks
  first, and three ideas of a message are offered. The other characters of the book are one click away. New prompt `chat.opening`: the character knows the first words the page showed.
- Every other page opens with a picture too (PAPER-171): library, examples, settings, classes, students, admin, sign-in, privacy and
  errors, each kind of page with its own character and colors.
- The analysis chooses the pictures of the book (PAPER-172): one more step picks a landscape, a color and clothes for each character,
  and writes their first words in English and in French. When it fails the analysis still succeeds, with simple pictures. A book
  analyzed before gets them with the button "Choose the pictures" on its page. Two new prompts: `book.scenery`, `book.firstWords`.

### Fixed

- Second review of the sensitive code (PAPER-141):
  - A reply cut because the visitor closed the page now counts its whole prompt in the budget.
  - An address such as `//Site.com/Page` no longer sends the reader to another site.
  - The browser of a visitor can no longer give the model replies that the character never wrote.
  - The teacher gets the alert e-mail about a student even when the one to the admin fails.
  - A summary that fails after the model answered counts in the budget of the class.
  - The pages of someone signed in are not kept by the browser (`no-store`): on a shared computer, Back shows nothing
    after the sign-out.
  - An IPv6 network (/64) counts as one address in the limits and the budgets by address.
  - The sign-in page no longer lets someone find the e-mail of the admin, and a new invitation ends the sessions of
    the teacher.
  - A message sent while the teacher gives a new code no longer brings the old code back.
- Review of platform mode (PAPER-141):
  - On SQL Server, dates with microseconds were refused, so most writes (sign-in, messages, classes) failed. The stores are
    now tested on SQL Server in the CI, not only the migrations.
  - What the privacy page promises is now done, at start and once a day: the IP hash leaves the costs after 30 days, and a
    student conversation is deleted 1 year after its last message even when the student still writes. Ended sessions, and
    locks and e-mail links older than 30 days, are deleted too. The sign-in of the admin no longer keeps the IP in clear;
    migration `0013` deletes the locks already stored.
  - The kill switch e-mail to a teacher led to a page that does not exist; it leads to `/teacher`.
  - A limit, a spent budget or a failed robot check is no longer shown as words of the character: the message goes back to
    the field with a notice, and is not sent again with the next one.
  - A closed class is said to be closed, and trying to enter it no longer locks the whole school for 15 minutes. A student
    sees why the chat is off (closed, budget, no model).
  - A student no longer sees the actions of the admin on the page of a book or a character (they were already refused).
  - Removing a student is confirmed on a page. A list of students with a wrong line creates nobody and stays in the field.
  - A teacher whose session ended is sent to the sign-in page instead of a 404. The Class tab tells a signed-in teacher or
    admin to sign out first. Dates are shown in Paris time everywhere.
  - A code typed with digits of another alphabet is a wrong code, not an error 500.
  - Budgets and conversation lists ask the database for the rows they need, instead of reading everything at each message.
- Teacher summaries (PAPER-155): the count of messages kept with a summary is the count of the conversation that was
  summarized. A message written during the AI call leaves the summary out of date.
- Student entry (PAPER-154): a successful join or code no longer resets the per-IP failure count, and IP failures older
  than 15 minutes no longer count. A student session cookie still has no expiry, and the server refuses a session older
  than 12 hours.
- A signed-in teacher stays a visitor in platform mode (PAPER-152): chat uses the public model, budgets, rate limits,
  Turnstile and moderation; a book not offered is 404; export and admin links stay hidden. The teacher session only adds
  the teacher header, `/teacher`, and the redirect of `/` to that page. The kill switch alert, the new-request mail and
  the forgotten-password mail are sent after the response, so a slow mail server does not delay the visitor and the
  public forms do not reveal an account by timing.

### Added

- Browser tests and documentation of platform mode (PAPER-156): desktop and phone journeys for the visitor home, the
  visitor budget, admin sign-in, a teacher request, a class, a student who comes back with the code, and the dashboard
  with "online" and an alert in red. Fake LLM and fake mail only. The privacy page states the facts of what is kept.
- Teacher dashboard (PAPER-155): a class page shows each student with an online mark when they wrote in the last
  5 minutes, the time of their last message in Europe/Paris, the spending of the month, and whether the chat is off.
  A student's page groups conversations by character and shows the full text, read only, with closed conversations
  marked. Summarize asks the class model once, on that click, and keeps the summary with the conversation; a later
  message marks it out of date, and a new click writes a new one. The cost counts in the class budget. A closed class
  may still be summarized. Kill switch alerts of the teacher's classes appear in red, with a text label, at the top of
  `/teacher` and of the class page. The teacher can delete one conversation or all of a student's, after a confirmation
  page. Another teacher, a student and a visitor get 404.
- Students in platform mode (PAPER-154): the Class tab asks for the 6-character class code and a first name with an
  initial. A new name creates the student and shows a 4-digit code once; a known name asks for that code. Five wrong
  codes lock the name for 15 minutes; failed attempts are also limited per IP, without counting successful entries.
  A class holds 40 students. The student session is an `HttpOnly`, `Secure`, `SameSite=Lax` cookie with no expiry.
  A signed-in student sees only the usable books of the class and their own conversations, continued from the server
  history. Chat uses the class model, `ClassChat.state`, class costs, moderation, and a rate limit with one reply at a
  time; there is no Turnstile. The teacher lists students with codes, creates them in advance, gives a new code,
  renames, removes, and prints the list. A student and their conversations are deleted 1 year after the last message
  (or after creation if they never wrote). Personal mode is unchanged.
- Classes in platform mode (PAPER-153): a signed-in teacher creates several classes on `/teacher` (name, books among those
  the admin offers to classes), sees the 6-character class code, edits name and books, closes and reopens a class, and asks
  for a new code. The code has no O/0/I/1, comes from `secrets`, and is unique on the site. Creating a class needs the tick
  "I informed my students" (and their families when needed); the date is stored. A short `/privacy` page states what is kept,
  how long, and who reads it. Limits default to 10 classes per teacher and 40 students per class. Budgets: 2 USD per class
  and 20 USD for all classes per calendar month, Europe/Paris. The admin edits the amounts and limits; spending shows each
  class and the total. Class costs never count in the site or visitor budgets, and visitor costs never count in a class.
  `ClassChat.state` says whether the chat of a class is on, and why not. A teacher never sees another teacher's class (404).
  Personal mode is unchanged.
- Teacher accounts in platform mode (PAPER-152): a public "I am a teacher" form (name, e-mail, school), linked from the
  home and sign-in pages, protected by CSRF, Turnstile when configured, and a rate limit per IP. Any e-mail is accepted.
  A new request mails the admin with a link to `/admin/teacher-requests`. The admin approves (the account is created and
  an invitation is sent) or refuses (the request is deleted, no e-mail). The invitation and the reset links set a password
  once; opening the link does not consume it. Teachers sign in with e-mail and password, no second factor; the session
  lasts 30 days in an `HttpOnly`, `Secure`, `SameSite=Lax` cookie. Forgotten password always answers the same way; a reset
  lasts 1 hour and ends the other sessions. Disabling a teacher ends their sessions and refuses sign-in and reset.
  A teacher session opens no admin page. The admin e-mail cannot be used for a teacher request or account; the public form
  answers the same as for any other address. A failing mail server never breaks the chat, the request form or an approval;
  an admin action says when the e-mail could not be sent. Each new kill switch alert mails the admin without the message
  text. Personal mode is unchanged: none of these routes exist.
- Sending e-mails in platform mode (PAPER-151): an e-mail port and an SMTP adapter (standard library, Brevo by default, any
  SMTP server, TLS required, a timeout). The four e-mails (teacher invitation, password reset, new teacher request, kill switch
  alert) are in French and English from the translation files, in the language of the recipient. Links are single-use, stored
  only as a hash, valid 7 days (invitation) or 1 hour (reset); a new link of the same purpose cancels the older one. Without
  SMTP settings the platform starts and logs once that e-mails are off. Personal mode needs nothing. Teacher accounts and the
  pages of those links come with later tickets.
- Safety (PAPER-148): the default chat prompt asks the character to stay appropriate for a young audience, in personal
  and platform mode. A prompt the user edited is not overwritten. In platform mode each visitor message is judged by
  OpenAI moderation before the character answers. Self-harm, sexual content involving minors, and threatening hate or
  harassment close the conversation: the character does not answer, the visitor sees a calm message with 3114 and 119,
  and an alert is stored for the admin at `/admin/alerts`. Other flags are answered normally. Without an OpenAI provider
  on the settings page, visitor chat is off and the admin sees a warning. A failed moderation call lets the message
  through. The judgement costs nothing in the budgets. Personal mode does not call moderation.
  A stored conversation judges only the new message. A history that is not stored yet is judged in one moderation
  call, and a blocked older message still closes the conversation.
- Platform mode (PAPER-147): the cost of each visitor chat call is computed from the tokens the provider reports and the
  price of the model, and stored without the text of the message. The search query of the passages counts, and so does a
  reply that fails or is cut after tokens were spent. A stream that sends `usage` twice (Groq) counts the tokens once.
  When a call reached the provider and no tokens were reported, the cost uses an estimate from the length of the text.
  Budgets: 1 USD a day for the site, 0.05 USD a day per visitor (the larger of visitor id and IP hash), reset at midnight
  Europe/Paris; editable on `/admin/budgets`, with the prices of the models. A model without a price cannot be chosen for
  the public or for classes. One reply at a time per visitor, and a few at a time per IP hash, so parallel messages cannot
  all pass the budget. When a budget, the rate limit (60 messages an hour per IP hash, editable) or a reply already under
  way stops a message, the chat shows a calm message and the rest of the site keeps working. `/admin/spending` shows today,
  each day and each visitor. Cloudflare Turnstile, when its keys are set, checks a visitor's first message on the server.
  IP addresses are stored only as an HMAC and deleted after 30 days; rate-limit rows older than one hour are deleted.
  Personal mode is unchanged: no check and no cost stored.
- Platform mode (PAPER-146): each visitor message and each reply are stored with the visitor id, the book, the character
  and the dates, with no time limit. A line under the public chat says conversations are kept and may be read by the
  admin. The admin lists conversations (newest first, by book, character and date), reads one in full, and can delete
  it. The owner can reopen a stored conversation and continue it; another visitor cannot read or write it, even by
  sending its id. Personal mode still stores nothing, and logs never hold a message.
- Platform mode (PAPER-145): a visitor sees the books the admin offers to the public and chats with their characters,
  without a key, using only the model chosen for the public. The home page shows 3 featured characters (one click starts
  the chat) and the other offered books, with a Sign in link on the page and in the footer. The admin page `/admin`
  chooses the chat model for the public and for classes, which books are offered, and the 3 featured characters; it says
  that only public-domain books and translations may be offered. A book not offered is not listed and answers 404. With
  no model for the public, visitors see that the chat is not available. Personal mode is unchanged.
- Platform mode (PAPER-144): `MODE=platform` turns on the admin account. `livingpaper create-admin` creates the one
  admin (Argon2 password, TOTP secret shown once with a QR code, hashed recovery codes) or resets its password and ends
  every open admin session; a second e-mail is refused. The admin signs in with the password and a TOTP code or an unused recovery code, and signs out.
  Sessions last 12 hours, live on the server, and travel in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` on HTTPS);
  only a hash of the id is stored. After 5 wrong attempts the e-mail or the IP waits 15 minutes. Without the admin
  session, the settings, add, import, export and every other change of data go to sign-in or 403. Personal mode, the
  default, is unchanged: no sign-in page and no sign-in link.
- The specification of LivingPaper 1.0.0, online for everyone and for classes (epic PAPER-141, PAPER-142):
  [docs/specs/platform.md](docs/specs/platform.md) and [decision 0014](docs/decisions/0014-personal-and-platform-modes.md). It
  replaces [decision 0004](docs/decisions/0004-no-authentication-in-v0.md): a **personal mode**, the default, stays exactly as
  today with no sign-in; a **platform mode** for an online site adds accounts, budgets, stored conversations and a kill switch.
  The owner decided every open point of the specification on 18 December 2026 (its section 12). Nothing changes in the
  application yet.
- A database for the new data of 1.0.0 (accounts, conversations, costs; the books stay JSON files), PAPER-143: SQLAlchemy and
  Alembic migrations, run at each start. In personal mode it is `data/livingpaper.db`, a SQLite file made by itself, with nothing to
  install; the online site gives its SQL Server with `DATABASE_URL` (driver pymssql, in the Docker image already). For now it holds
  one table only, `schema_info`. The CI runs the database tests on a SQL Server container too.

### Changed

- Finishing (PAPER-167): amounts such as "$0.40" or "less than $0.01"; dates in the words of the language ("22 December 2026, 13:05"); a
  printed list made of slips to cut, with the address, the class code and the code of the student, without the menu; the conversations
  of the admin 50 at a time; the spending of the last 30 days, with the 20 visitors who cost the most. A double click on "Approve" no
  longer says that the e-mail failed.
- A teacher opens every book offered to classes, and tries it from a class (PAPER-166): the characters answer with the model, the
  moderation and the budget of that class, and nothing is kept. Another class pays nothing.
- The admin lands on a dashboard (PAPER-165): new alerts and waiting requests, a list of what is left to open the site, the spending of
  the day and of the month, and a link to every page. The menu goes from ten entries to four. The offer page moves to `/admin/offer`.
- The summary of a book and the short descriptions of its characters are shown in the language of the reader (PAPER-164). The three
  included books carry their French texts; the others are translated once, on a click on the page of the book, and the texts are kept
  with it, in its file and its exports. A text without a translation is shown in English. The personality profiles stay in English.
- An alert is marked as handled, by the admin and by the teacher, each for themselves (PAPER-163): only the new ones are red at the
  top of their pages; the handled ones stay readable.
- A teacher deletes a class, and the admin the account of a teacher, each after a page that says what goes: students, codes,
  conversations and alerts (PAPER-162). The lines of cost stay.
- The page of a class shows its code and the students, one line each; its name, books, code and closing are on a settings page, and
  what concerns a student is on the page of the student, where conversations are listed by their first words (PAPER-161). Creating
  a class opens it.
- A student who comes back continues a conversation from the home page, the page of the book or of the character, or starts a new
  one (PAPER-160). Their code is shown large. Leaving a conversation they can find again asks nothing; a closed or full one offers
  a new one.
- The home page of a visitor is a choice of three characters (PAPER-159): one click on Emma Bovary, Cyrano or Alice and the chat
  opens. The admin offers the three included books in one click; with no character chosen, the page picks them itself. The menu of
  a visitor holds three links.
- One sign-in page for the admin and the teachers (PAPER-158): an e-mail and a password. The admin then gives the authenticator
  code, or a recovery code, on a second page. `/teacher/sign-in` leads there. A teacher whose session ended comes back to the page
  they wanted.
- **The interface is in French and English** (PAPER-149): the language switch is shown at the top of every page, and a
  browser set to French gets French. English stays the source and the fallback. The `LANGUAGES` setting now defaults to
  `en,fr`; `LANGUAGES=en` brings back English alone, without the switch. The French texts were reread page by page:
  clumsy sentences rewritten, the same word for the chat everywhere (« discussion »), and non-breaking spaces before
  `:`, `?` and inside « ».

## [0.9.0] - 2026-12-14

### Changed

- **The server is written in Python** (epic PAPER-116, [decision 0013](docs/decisions/0013-move-to-python.md)): FastAPI and
  Jinja2 templates with the same pages, LangChain for the calls to the models, LangGraph for the analysis and the chat. The
  interface, the data folder and the Docker volume are the same. How each part maps from the .NET version:
  [docs/python-backend.md](docs/python-backend.md). **When you update:**
  - **enter the keys of your providers again** on the settings page: the keys saved by the .NET version (ASP.NET Data
    Protection) cannot be read by Python; your providers, models, books, examples, prompts and passages are kept;
  - an analysis left unfinished by 0.8.0 starts over;
  - to go back, run the image `:0.8.0` on the same volume and enter the keys again there (0.8.0 ignores `analysis.db` and
    `keys/settings.fernet.key`).
- From source, the application starts with `uv run livingpaper` from `backend/` and listens on port 8080 (it was `dotnet run`, on
  port 5059). The evaluation tool is `uv run livingpaper-evals`.
- Langfuse: each chat message is its own trace, grouped by the session of the conversation.

### Added

- `RAG_QUERY_MODE=tool`: the chat model gets a tool to search the passages of the book when it needs to.

### Removed

- The .NET code (`src/`, `tests/`, `tools/`, the solution), PAPER-128. The files the pages use (CSS, scripts, fonts, translations)
  and the default prompts moved into the Python package.

### Fixed

- The messages of the application itself (an analysis that starts or ends, the examples offered) are shown in the log again;
  `LOG_LEVEL` chooses the level, `INFO` by default (PAPER-131).
- The connections to the providers are shared and reused, and closed when the application stops: each chat message used to
  open new ones and leave them open (PAPER-132).
- A character sheet saved while the passages of its book are turned into vectors is no longer lost when the indexing writes
  its progress (PAPER-133).
- An analysis retried after a change of `ANALYSIS_PAGES_PER_PART` starts over instead of mixing the parts of two cuts of the
  book, which could read pages twice or fail as unexpected (PAPER-134).
- The analysis writes the book, and the settings page its file, in a thread: the chat no longer pauses while they wait for the
  disk (PAPER-135).
- The page of a big book with passages no longer builds its whole export file each time it is shown to say what the export
  leaves out: the answer is kept until the book or its passages change (PAPER-136).

### Security

- Every answer says it may not be shown inside a frame of another site (`X-Frame-Options: SAMEORIGIN`) and must not be read as
  another type (`X-Content-Type-Options: nosniff`); a request without a file larger than 3 MB is refused before it is read; a
  damaged encryption key file no longer breaks the settings page: the keys are entered again and the damaged file is kept
  aside as `settings.fernet.key.damaged`; a new key file is readable by its owner only from its creation (PAPER-137).

### How it was built

- **The server starts its move to Python** (PAPER-116): FastAPI, Jinja2 templates with the same pages, LangGraph for the
  analysis and the chat. It is built step by step in `backend/`, next to the .NET code, which stays the version you run until
  the Python one does everything the same. First step (PAPER-117): the base of the project, the texts of the interface,
  the protection of the forms, the files of the pages with their version, and the canonical addresses.
  Second step (PAPER-118): the books, their characters and the prompts, read and written in the same files as before (a book
  written by one version opens in the other), and the renaming of the oldest book addresses.
  Third step (PAPER-119): the pages that read, the same HTML as before: My library, Examples, the page of a book with its
  progress, the error pages, the language switch and the design page in development.
  Fourth step (PAPER-120): the settings, the same pages as before. Providers are connected and their models searched, kept
  and chosen for each use; the calls go through LangChain, with the same rules (no redirect followed, time limits, no error
  body shown). The keys are encrypted with a key of the Python version (`data/keys/settings.fernet.key`): a key saved by the
  .NET version cannot be read by it and must be entered again on the settings page.
  Fifth step (PAPER-121): adding a book (EPUB or PDF, checked by its content, 20 MB at most) and deleting one. The text of a
  book and its parts are the same as with the .NET version; PDFs are read with pdfminer.six. Until the analysis comes to the
  Python version (PAPER-122), a book sent waits.
  Sixth step (PAPER-122): the analysis, as a LangGraph graph (read each part, merge the characters, then the profiles, the
  summary and the story, then the plot), run in the background one book at a time, with the same prompts, limits and retries
  as before. What each step found is kept in `data/analysis.db` (LangGraph's SQLite checkpointer), so a failed or cut
  analysis is retried from the library or its page and resumes where it stopped; it is deleted once the book is done, or with
  the book. The steps kept by the .NET version are not read: an analysis it left unfinished starts over.
  Seventh step (PAPER-123): the passages of books. With a model chosen for vectorization, an analysis reads each part passage
  by passage, keeps the passages with their scenes in `data/rag.db` (SQLite with sqlite-vec, the same file and format as the
  .NET version, which is read as it is) and turns them into vectors; a failure there does not fail the analysis. The page of a
  book says where its passages are, with a button to index them again, run in the background. The characters use them in the
  chat with the next step (PAPER-124).
  Eighth step (PAPER-124): the sheet of a character (read and edit) and the chat, with the same page and script. Each message
  runs a small LangGraph graph: the passages are searched as before (`RAG_QUERY_MODE` rewrite, recent or last), then the reply
  streams as NDJSON. A new mode, `RAG_QUERY_MODE=tool`, gives the chat model a tool to search the passages when it needs to
  (new prompts `chat.searchTool` and `chat.toolStory`, added to `data/prompts.json` by themselves); a model that cannot use
  tools gets the passages of the `recent` mode. Langfuse tracing is not in the Python version yet.
  Ninth step (PAPER-125): export, import and the examples. A book is downloaded with its passages and vectors in the same file
  as before (30 MB at most, vectors then passages left out when it is larger); a file of either version imports in the other.
  An imported file is checked before anything is kept, and its vectors are used only once one passage shows they are those of
  the model chosen, checked in the background. An example is copied into the library with its passages, and indexed on
  demand from its page. A form refused for its token no longer leaves the file it carried in a temporary file.
  Tenth step (PAPER-126): Langfuse and the evaluation tool. With the same `LANGFUSE_*` variables as before, the analysis, the
  chat and the connection test are traced with the Langfuse SDK and its LangChain callback (same rules: off without the keys,
  no prompt or reply without `LANGFUSE_CAPTURE_CONTENT=true`, never a key, an address or an upstream error). The messages of a
  conversation are now one trace each, grouped by the Langfuse session of the conversation. The evaluation tool is ported with
  its four commands (`uv run livingpaper-evals run`, `compare`, `latency`, `charts`): same files, same run files (the 326 kept
  runs are read), same pages and the same pictures, byte for byte; a run is still a Langfuse experiment with its scores.
  Eleventh step (PAPER-127): the browser tests, the image and the CI. The 28 browser scenarios run against the Python version
  with Playwright for Python and a fake model server. `backend/Dockerfile` builds its image (amd64 and arm64, the same `/data`
  volume, port and user as the .NET image, so an existing volume is used as it is). The CI runs them, checks the licenses of the
  Python dependencies, builds the image and starts it on a data folder with a book of the .NET version.

## [0.8.0] - 2026-11-29

Connect a provider once, search its models, and say which one does what. Your settings are converted by themselves (see
**Changed**; copy your data folder first if you may go back). Books need nothing: no new analysis, no new indexing.

### Added

- **The models of a provider are searched on a page of their own** (PAPER-112): the search answers as you type, with
  filters (chat, vectorization, free), and "Keep" saves the ones you like. Each model shows what it can do, its context
  and its price when the provider gives them. Models whose context is too small are hidden, and counted. A kept model
  fills the uses that have none.
- **The vectorization models of OpenRouter can be picked** (PAPER-110): they are listed apart by OpenRouter, so
  `baai/bge-m3` could not be found. Lists of up to 2,000 models are read (500 before).

### Changed

- **New settings** (PAPER-111): one page that says which model does what, each with a search among your models, then your
  providers. A provider is connected from OpenRouter, OpenAI, Ollama (key or address only) or any compatible server, and
  its key can be replaced without losing its models. The three tabs of 0.7.0 are gone.
- **A use needs a minimum context** (PAPER-111): 64,000 tokens to analyze books, 8,192 to chat, 2,000 for vectorization.
  A model whose context the provider does not give is never refused, and the choices you made before stay.
- **Settings are kept as providers and their models** (PAPER-109): an address and a key are saved once for all the models of a
  provider. `data/settings.json` is converted when the settings are first saved; the old file is copied to
  `data/settings.v1.json`. To go back to 0.7.0, put that copy back as `settings.json` (it is deleted as soon as you delete a
  provider or replace a key, so that no key you removed stays on disk).

### Known limits

- **Models saved before this update** keep no context or price: they are never refused for their size, and show these facts
  once you remove them and keep them again. The names you had given your models are not kept when the provider is a known
  service.
- **Claude** is not proposed as a provider yet: it has not been tested with the application.

## [0.7.0] - 2026-11-29

A clearer interface: a shorter way to the first conversation, a chat that fits a phone, settings in three tabs, an analysis
that shows where it is, and errors that are seen. Books analyzed with 0.5.0 or 0.6.0 need nothing: no new analysis, no new
indexing.

### Fixed

- **"Add a book" no longer says the text is not kept when it is** (PAPER-105): with a model for vectorization, the
  introduction says that the text is kept with the book, cut into passages, and goes into its export.
- **A cut reply says the connection was lost** (PAPER-106): it said that the model "could not be reached", although it had
  started to answer.
- **A form sent too late says so** (PAPER-37): it showed "Page not found". An unexpected error now has a page of its own,
  with no detail of the exception, instead of an empty answer.
- **A refused form is seen** (PAPER-37): a summary at the top of the settings and of a character's sheet says what is wrong and
  leads to the field; it was below the screen.
- **A failure while the application starts no longer stops it** (PAPER-37): if the books left over by a restart cannot be
  found again, the kind of error is logged and the application keeps running.

### Changed

- **The analysis of a book reads like a table of contents** (PAPER-104): one chapter per step, whose dotted line fills as it
  advances and moves while it is at work, with where it stopped when it fails.
- **"Add a book" says what happens** (PAPER-102): before the button, which model receives the text of the book (and which one
  vectorizes it), that the analysis takes minutes and uses tokens; "Replace" says that edited profiles are deleted too, even
  if the new analysis fails.
- **The end of a conversation** (PAPER-101): a reply that stops halfway stays on the page, said to be interrupted, and the error
  is shown in the conversation; leaving a conversation asks first, with the way back or when the page is closed or reloaded.
- **A shorter way to the first conversation** (PAPER-100): an empty library proposes the examples; the page of a book opens on
  its characters, with quiet "Chat" buttons and a "Profile" link; the sheet of a character offers the chat under its title.
  With no model to chat, a note with a link to the settings replaces the chat buttons.
- **The chat fits a small screen** (PAPER-43): one line of head instead of the menu, the large title and the warning; a field of
  one line that grows with the text. The conversation went from 160 to about 450 px high at 360×640, and Send stays on the screen.
- **An empty conversation says where to start** (PAPER-43): the spoiler warning, the description of the character, three openings
  that are sent as soon as they are chosen, and the fact that nothing is saved.
- **The settings in three tabs** (PAPER-103): "Who does what", "My models" and "Add a model", each a page of its own.
- **Adding a book is at the top of the library**: "Add a book" and "Import a book" no longer sit under the list.
- **Page headers** (PAPER-48): the spoiler warning is one line under the title of a book and of a character, before any text
  that could give the ending away; the way back is in small capitals, closer to the title and easier to touch.

### Added

- **A comparison of nine inexpensive models** (PAPER-97): 135 questions each on the three examples (staying in role, facts, traps), one try,
  with the same passages. DeepSeek V4.1 Flash came first in staying in role and was the cheapest; the judge, Claude Haiku 5.5, is
  one of the nine. Table and chart in the README, details and limits in [evals/README.md](evals/README.md), runs and the script
  that draws the chart in the repository.
- **New screenshots in the README** (PAPER-107), of the pages as they are now.
- **Graphify as an optional tool for contributors**: how to install it on your own machine, in
  [CONTRIBUTING.md](CONTRIBUTING.md); its output is ignored by git.

## [0.6.0] - 2026-11-27

Characters make up fewer facts, and find the right passage after a change of subject. Books analyzed with 0.5.0 need nothing:
no new analysis, no new indexing. A prompt you never edited is updated by itself.

### Added

- **A measure of the whole work on the passages** (PAPER-95): 212 new questions on four books, a judge for questions the book
  cannot answer, two models, four steps from the whole story to the present chat
  ([report](docs/experiments/before-and-after.md)). Right answers went from 61 to 78 % and from 45 to 77 %, false statements
  from 21 to 5 % and from 41 to 14 %; follow-ups do worse with the two searches. The README shows it; the earlier results on
  the role moved to `evals/README.md`.

### Changed

- **A new subject is no longer drowned by the earlier messages** (PAPER-94): the chat makes two searches of the passages,
  one with the recent messages for one passage, one with the last message for three. `RAG_PASSAGES` is now 4 by default. By
  the search alone, the expected passage of a new subject was found in 11 of 60 cases with the recent messages only, and in
  46 with the last message only. Over 81 questions, right replies went from 29 to 63; short follow-ups did a little worse
  (5 to 3 of 7) ([experiments](docs/experiments/admitting-not-knowing.md)).
- **A character that does not find the answer says so** (PAPER-92): asked for a fact of its story that it was not given, it
  now says in its own voice that it does not remember and asks for a more precise question, instead of making one up. The
  default `chat.system` changes (an unedited one is updated). The evaluation tool counts the replies of each grade. Measured:
  fewer invented answers, and fewer right ones with the whole story
  ([experiments](docs/experiments/admitting-not-knowing.md)).

### Security

- **A reply of a model can no longer fill the memory or never end** (PAPER-31): reading it stops at a line over 1 MB, a
  text over 1,000,000 characters, or after 30 minutes. It is not retried, and the page says the reply was too long.

### Known limits

- **With no model for vectorization** (the whole story), the new rule also loses right answers: on 60 questions with one free
  model, 35 to 24, while false ones fell from 14 to 6. To go back, replace in `chat.system` (`data/prompts.json`) the rule
  that starts with "You lived your story" by the earlier one: "You know your whole story, from the beginning to the end of
  the book."
- **Follow-ups** such as "And where did he go?" are answered right less often with the two searches than with one
  ([report](docs/experiments/before-and-after.md)).

## [0.5.0] - 2026-11-26

### Added

- **A model for vectorization** (PAPER-81): a third, optional choice in the Settings page, for an embedding model (any
  OpenAI-compatible `POST /embeddings`, local or online). The model is tried when it is chosen. It turns the passages of a book
  into vectors, so that the chat can find them ([specification](docs/specs/rag.md), decision 0011).

- **Three passages by default** (PAPER-91), after 60 more questions on the three examples with two models (see the experiments): their
  grades showed no clear difference between 3 and 5 passages, and 3 make the prompt about a quarter shorter than 5.
  `RAG_PASSAGES=5` gives the earlier number.
- **Examples with the passages of their book** (PAPER-89): *Alice's Adventures in Wonderland*, *Cyrano de Bergerac* and
  *Madame Bovary*, analyzed again from their English text (Project Gutenberg) with DeepSeek V4.1 Flash, with their passages
  and `bge-m3` vectors: with that model, indexing one computes nothing. A few sentences of the analyses were corrected by hand
  against the text. The five earlier examples, *Around the World in Eighty Days* and *The Jungle Book* included, are archived
  in `examples/archive/`. The README recommends a multilingual model for vectorization, and its screenshots show the examples
  of today.
- **Passages travel with a book** (PAPER-88): the export of a book with passages holds them, their scenes and their vectors,
  with a warning that the file holds the text of the book; a file may now be 30 MB at most (1 MB without passages), and leaves
  the vectors out rather than go over. An import validates them (a wrong file is refused whole) and checks in the background
  that the vectors are those of your model before they are used. An example shipped with passages can be indexed from its page,
  and keeps them when added to the library. `data/rag.db` is brought up to date by itself.
- **A clear message for a file that is far too large** (PAPER-88): on "Add a book" and "Import a book", an upload too large
  to be read brings the form back with the reason, instead of a bare error of the server.
- **Factual evaluation and measured defaults** (PAPER-87): 26 factual questions on *Madame Bovary* with their expected
  answers, a judge of accuracy, and options of the evaluation tool to search the passages of an indexed book (`--book-data`,
  `--embedding`, `--query-mode`, `--passages`), with what was searched and found kept and reported. From the measures
  ([experiments](docs/experiments/passages-of-the-book.md)), the chat searches the recent messages as they are and first gave
  the character 5 passages (before: a query written by the chat model, and 3).
- **The chat uses the passages of the book** (PAPER-86): for an indexed book, the character gets the short plot and the
  passages that answer the message in place of the whole story. `RAG_QUERY_MODE` and `RAG_PASSAGES` tune the
  search. If the search fails, the reply uses the whole story, and says so. New prompts `chat.passages`
  and `chat.searchQuery`.
- **The passages are indexed** (PAPER-85): at the end of an analysis, each passage, under a header with its scene and who is
  there, is turned into a vector. The page of a book says where its passages are and offers **Retry indexing** or **Re-index**
  (after another model is chosen), which run in the background. A failed indexing does not fail the analysis. The tokens of
  the vectors are shown.
- **A short summary of the plot** (PAPER-84): written at every analysis from the story of the book, kept in the book file
  (`schemaVersion` 4; versions 1 to 3 are still read).
- **The passages of a book and their scenes** (PAPER-84): with a model for vectorization, the analysis reads each part as
  numbered passages, asks which passages each scene covers, and keeps them in `data/rag.db`; deleting a book removes them.
  New prompts `analysis.passageRanges` and `analysis.plotSummary`; `analysis.readPart` gained `{passageRanges}` (an unedited
  one is updated).
- **An index of passages** (PAPER-83): `data/rag.db`, an embedded SQLite database with the sqlite-vec extension, keeps passages
  of books and their vectors and finds the closest ones. If it cannot be used, the Settings page says so.
  New dependencies: `Microsoft.Data.Sqlite` (with SQLite) and `sqlite-vec` (a prerelease).

### Changed

- **The Docker image is compiled for its processor** (PAPER-83) without emulation, and holds the native libraries of that
  processor only.
- **A model you add fills the empty choices** (PAPER-81): until now only the first model was chosen by itself. While a choice is
  empty, the new model is tried once, to fill analysis and chat, or vectorization alone when it refuses to chat and can
  vectorize. A choice already made is never replaced. A provider with no list of models now also accepts a model that only
  vectorizes.

### Fixed

- **The end of a long story was lost** (PAPER-64): a story over 24,000 letters was cut there, so the characters did not know
  how the book ends. Its longest scenes are now shortened instead; every scene and the ending stay. The same for the summary of
  the plot. The summary of one scene was also cut at 600 letters, losing the end of busy scenes: the limit is now 1,500. A book
  already analyzed does not change: send it again to repair it (the shipped example *Madame Bovary* is still cut).
- **Paragraphs of an EPUB** (PAPER-82): in many books, those of Project Gutenberg among them, every line of the file was read as a
  paragraph, cutting sentences in two. A line break of the file is now a space, as in a browser; paragraphs, `<br>` and the other
  blocks still start a new line. Books already analyzed do not change.

## [0.4.0] - 2026-11-23

### Fixed

- **The chat was never traced**: ASP.NET Core's unsampled request activity made the default sampler drop the reply's span. All spans are
  now recorded.

### Changed

- **The characters stay in their role better** (PAPER-76): the default `chat.system` prompt now asks the character to live in the time of its story,
  not to act as an assistant, never to mention a prompt, a model or an author, to answer in the language of the last message, and to write no
  stage directions such as "(sigh)". Measured on the same 40 questions, the average grade went from 4.35 to 4.92 with DeepSeek V4.1 Flash, from
  4.08 to 4.90 with Claude Opus 5.5 and from 3.58 to 4.50 with GPT-5 mini; a second character (Cyrano) went from 4.28 to 4.73. Details and limits in
  `evals/README.md`. A `data/prompts.json` whose chat prompt is still exactly one of the earlier defaults is updated to the new one at start-up; a
  prompt you edited is never touched (`ReplacedDefaults`). The earlier prompts are kept in `evals/prompts/` to replay the baseline.

### Added

- **Haiku and Gemma with the new chat prompt** (PAPER-78): the two models that had only a baseline were run again (40 questions, one try each), so the
  five models have their grade before and after the change of prompt in the README, `evals/README.md` and the charts. Haiku 4.12 to 4.35, Gemma 3 4B
  2.83 to 2.85: the prompt helps the models that follow a long list of instructions, and a small local model not at all. The labels of the chart of the
  price no longer overlap when two models are close.

- **`charts`: the charts of the README** (PAPER-76): `dotnet run --project tools/LivingPaper.Evals -- charts` draws, from the published runs, their
  times and `evals/prices.json`, three pictures (grade before and after the change of prompt, grade against the price, time to answer), each as
  an SVG for a light and for a dark page (`docs/images/evals/`), so GitHub shows the one that matches its theme. The price file now carries a
  display name for each model.

- **`latency`: the time to answer of each run** (PAPER-76): `dotnet run --project tools/LivingPaper.Evals -- latency <run> [<run> ...] [--out <file>]`
  reads from Langfuse how long the model of the chat took (mean, median, slowest tenth) and when its first text arrived, for the calls of each
  run, and can write them as JSON. The 18 runs of 23 November 2026 (baseline, new prompt, free and local models) are published in
  `evals/published/` with their figures in `evals/published/latency.json`, and the README gives the results and their limits.

- **First baseline of the characters** (PAPER-76): Emma Bovary on five models (DeepSeek V4.1 Flash, Haiku 5.5, Opus 5.5, GPT-5 mini, Gemma 3 4B) and
  Cyrano on one, graded by Haiku 5.5. The results, their reading and their limits are in `evals/README.md` and the README; the 9 runs are in
  `evals/published/`.
- **Ready for the first real runs** (PAPER-76): 40 questions for Emma (8 per category, 10 in French, 7 other languages) and 20 for Cyrano in a
  separate file as a second character; a run file keeps a short signature of the chat prompts and an optional `--label`; `--prompts-file` tries
  another prompts file without touching yours; `--max-tokens` sets a ceiling on the length of a reply (`OpenAiCompatibleOptions.MaxOutputTokens`, off
  by default, the site sends none), which keeps an expensive model from being refused by an OpenRouter key that has a spending limit.
- **Evaluation of the characters** (PAPER-76, decision 0010): `tools/LivingPaper.Evals`, a console tool that puts 20 questions to Emma
  Bovary through the real chat, has a judge model grade each reply from 1 to 5, and prints the averages by category with the tokens used.
  It chooses the models in the list of the Settings page (or adds one), and needs neither the site running nor a new dependency. The
  questions (`evals/bovary/questions.json`) and the judge prompt (`evals/judge.json`) are versioned in the repository. Sending the runs
  to Langfuse, comparing two runs and measuring the judge against human grades come in the next steps; see `docs/evals.md`.
- **`compare`: two runs side by side** (PAPER-76): `dotnet run --project tools/LivingPaper.Evals -- compare <run A> <run B>` shows the average
  by category, the overall difference with a 95% interval (paired over the questions, so a small gap is not mistaken for a real one), the
  questions that differ most, warnings when the runs are not comparable (other judge version, dataset...), and the tokens and cost of each
  run from `evals/prices.json`. It reads the two files only: Langfuse is not needed.
- **Easier to read and to diagnose a run** (PAPER-76): the run file writes accents as they are (not as unicode escapes), and keeps what the
  judge wrote when its answer was not a grade (`judgeAnswer`, only then), so a `judge:invalid-verdict` can be understood.
- **Runs kept and sent to Langfuse** (PAPER-76): every run is saved in `evals/runs/` (ignored by git: it holds the replies); a run worth
  sharing is copied to `evals/published/`. With the `LANGFUSE_*` variables set, the tool also creates the dataset in Langfuse, one trace
  per answer (an experiment, environment `experiment`) and the grades as scores; `--local-only` skips it. The configuration of the exporter
  moved from `Web` to `Infrastructure` to be shared (one package added there: `Microsoft.Extensions.Configuration.Abstractions`, MIT).
- **A conversation with a character is one trace in Langfuse** (PAPER-75): the page sends an id (not stored) with each message, used as the
  trace id and the session; each reply is a `chat-reply` span in it.
- **`.env` read by `dotnet run` in development**: the file was only read by Docker Compose, so the Langfuse variables never reached a
  locally run application. Variables already set in the terminal win.
- **Langfuse tracing of the model calls** (PAPER-75, decision 0009), optional: set `LANGFUSE_BASE_URL`, `LANGFUSE_PUBLIC_KEY` and
  `LANGFUSE_SECRET_KEY` and each analysis (a step for each part, merge, profile, summary, story) and each chat reply is traced with
  model, tokens, duration and outcome. Off while the keys are empty. Prompts and replies, which hold the text of the books, are
  sent only with `LANGFUSE_CAPTURE_CONTENT=true`. New dependencies: `OpenTelemetry.Extensions.Hosting` and
  `OpenTelemetry.Exporter.OpenTelemetryProtocol` (Apache-2.0).

## [0.3.0] - 2026-11-17

### Changed

- **A book is at the address of its title** (PAPER-75, decision 0008): `/books/cyrano-de-bergerac` instead of 32 random characters. A
  number is added when the address is taken (`cyrano-de-bergerac-2`, for example a copy of an example). The examples have their
  slug as `id`. A book that is replaced keeps its address. The old addresses are not redirected.
- **Migration at start**: the books of an existing library are renamed (file, steps, waiting text). **Back up the `data/` volume
  before updating.** The format of the files is `schemaVersion` 3; versions 1 and 2 are still read, and an imported file with an old
  identifier gets the address of its title.
- A stray file such as `notes.json` in `data/books/` is now listed as unreadable, because its name could be an address.
- The README is shorter (PAPER-74): the detailed reference (prompts, models and keys, books, analysis, chat, examples, export and
  import) moved to `docs/reference.md`. The README gains a release badge, a "Try the examples" section and the published Docker
  image in the quick start.

### Added

- The release workflow creates the GitHub Release when a tag `v*` is pushed (PAPER-73), with the notes of that version taken from
  this file (`.github/scripts/changelog-section.py`). It fails when the version has no section here.

## [0.2.0] - 2026-11-16

### Added

- Five examples in the new format, with the story of the book (PAPER-67), analyzed with gpt-5-mini: Alice's Adventures in
  Wonderland, Around the World in Eighty Days, Cyrano de Bergerac, The Jungle Book and Madame Bovary. The story of Madame Bovary
  is cut at its scene 80 and does not tell the end of the book: it is to be redone (PAPER-64).

- The characters know the story of the book (PAPER-51, see `docs/decisions/0007-story-of-the-book-scene-by-scene.md`). The
  analysis lists the scenes of each part (what happens, who is present: PAPER-53), writes the story of the whole book scene by
  scene in 800 to 3,000 words according to the length of the book (new prompt `analysis.storySummary`), and the chat gives it to
  the character (new prompt `chat.story`, variable `{story}` of `chat.system`: PAPER-55). A part the model's content filter
  refused, or that gave no scenes, leaves a hole: the story is then partial (`storySummaryPartial`). The prompts ask for concrete
  events only (no commentary), named characters only, and the end of the book; a story more than a tenth over its word budget is
  asked again, up to twice, with a tighter limit, and the shortest is kept (never cut in the middle). The pages that Project
  Gutenberg wraps around a book (header, license, donations) are left out of what the analysis reads, so they no longer become
  scenes of the story; the prompt also tells the model to ignore anything that is not the story.
- A favicon: an open book, black on white (PAPER-63). `favicon.svg`, `favicon.ico` and `apple-touch-icon.png` are declared on every page.
- While a book is analyzed, the page says what it is waiting for after the profiles (PAPER-66): "Writing the story of the book (try 1 of 3)",
  "The story was too long: writing it again, shorter (try 2 of 3)", or "Finishing the summary of the book", instead of staying
  on "10 of 10 profiles written".
- The file of a book has a `storySummary` field (PAPER-54): `schemaVersion` is 2, files of version 1 are still read and have no
  story, so their characters chat as before. An imported story is limited to 24,000 characters.

### Changed

- The profile of a character is 200 to 400 words (it was 150 to 300) and no longer retells the story, which has its own text
  (PAPER-52). Its limit is 4,000 characters (it was 3,000). Prompts already in `data/prompts.json` are never overwritten: the new
  prompts (`analysis.storySummary`, `chat.story`) are added, but `analysis.readPart`, `analysis.characterProfile` and `chat.system`
  keep their old text until you copy the new one from `prompts.default.json`; until then the story is partial or left out of the chat.
- The three examples of version 0.1 are archived in `examples/archive/`, which the application does not read (PAPER-56): they have
  no story.
- The addresses are in lowercase and plural (PAPER-59): `/settings`, `/examples`, `/books/{id}`,
  `/books/{id}/characters/{position}/chat`, `/books/{id}/export`. The old addresses (`/Settings`, `/Book/{id}/...`, any capitals)
  are redirected for good (301), so each page has a single address; forms and the chat are not affected.
- The interface is in English only for now (PAPER-57): the language switch is hidden and a browser or an old cookie asking for
  French gets English. French stays translated and tested; the `LANGUAGES` setting (`en,fr`) brings it back, with the switch.
- The name of the uploaded file is no longer shown (PAPER-61): not in the library, not in the examples, not on the page of a
  book. It is still kept in the JSON file of the book.

### Fixed

- The link "Back to the library" (and "Back to the examples") on the page of a book works again (PAPER-62): it led to
  `/books/~/` because `~/` was not resolved inside a C# expression.
- The interface and the documentation no longer say that LivingPaper can be tried without a key (PAPER-58): the examples can
  be read without a key, but chatting with a character needs a model chosen for the chat.
- The Settings page no longer promises that any provider that speaks the OpenAI API will do (PAPER-60): it asks for a provider
  with an OpenAI-compatible chat API and names OpenAI, Ollama and LM Studio as examples.

## [0.1.0] - 2026-11-12

### Added

- Publication of the repository (PAPER-21): a CLA workflow (`.github/workflows/cla.yml`) asks external contributors to sign
  `CLA.md` in their first pull request and records the signature on the branch `cla-signatures`, with no external service;
  screenshots in the README (`docs/images/`); Dependabot no longer proposes a major version of the .NET images.
- CodeQL runs with the default setup of GitHub (Settings, Code security) instead of the workflow `codeql.yml`, which is removed:
  GitHub refuses the results of both together, and it made the pull requests fail.
- The CI runs on Ubuntu 24.04 instead of `ubuntu-latest`, which moved to Ubuntu 26.04, where Playwright cannot install Chromium.

### Fixed

- The folio ("LivingPaper, version 0.1.0") is centered at the foot of the page; it was a narrow block on the left.

- Choose the model in a list (PAPER-26): in Settings the user types a name, an address and a key, presses "Get the models",
  chooses a model in the list the provider returns (`GET {baseUrl}/models`) and saves it. The list proves that the key works,
  so nothing else is tested. The draft, key included, stays in the memory of the server (15 minutes, 5 drafts at most, never on
  disk) and the page only carries a random identifier: the key never comes back to the browser. A provider with no list of
  models (HTTP 404, 405, 501 or an answer that is not a list) falls back to typing the model, which is tested with a short
  request before it is saved, as before. The addresses are checked as for the chat, no redirect is followed, the answer is
  limited in time and in size, and no error body, address or key appears in a message. This replaces the former form with a
  free "model" field. New classes: `IModelCatalog`, `PendingProviderStore`, `OpenAiCompatibleModelCatalog`.

- Version number (PAPER-20): the version is written once, as `<Version>` in `Directory.Build.props`, and shown in the folio at
  the foot of every page ("LivingPaper, version 0.1.0", translated). A test checks that the page shows the version of the
  project. The release tag is `v` followed by that number (`v0.1.0`), and the image published for it carries the same version.
- Release image (PAPER-19): pushing a tag `v*` runs the build and all tests, then publishes the Docker image to GitHub
  Container Registry for amd64 and arm64, tagged `0.1.0`, `0.1` and `latest` (from `v0.1.0`), with the OCI label
  `org.opencontainers.image.version`. The workflow uses the `GITHUB_TOKEN` (no secret) and `packages: write` only; the CI
  workflow is reused with `workflow_call`. `docs/how-to-run.md` explains how to run the published image.
- Solution skeleton: .NET 10 solution with the hexagonal layers (`Domain`, `Application`, `Infrastructure`,
  `Persistence`, `Web`), one test project per layer, architecture tests that guard the allowed dependencies,
  a smoke test of the web application, and a GitHub Actions workflow that builds and tests every push.
  Tests use xUnit v3 on Microsoft.Testing.Platform.
- JSON storage of analyzed books (PAPER-4): `Book`, `Character` and `BookId` in the Domain, the `IBookRepository` and
  `IAnalysisStepStore` ports in the Application, and JSON file adapters in Persistence. One file per book
  (`books/{id}.json`) with a `schemaVersion`, atomic writes (temporary file then rename), length limits per field,
  tolerant reading (an unreadable file is reported without breaking the list) and intermediate analysis steps in
  `books/{id}.steps.json`.
- Editable prompts (PAPER-15): all six prompts (`analysis.readPart`, `analysis.mergeCharacters`,
  `analysis.characterProfile`, `analysis.bookSummary`, `chat.system`, `llm.connectionTest`) live in `data/prompts.json`
  instead of the code. The defaults (`prompts.default.json`, in English) are copied in full on the first start; after an
  update only the missing prompts are added and an existing prompt is never overwritten. Prompts are read again at
  every use. An invalid file (bad JSON, missing or empty prompt, unknown variable) is an explicit error naming the
  file and the prompt, never a silent fallback. The data directory is set with `DATA_DIRECTORY` (default `data`).
  First `README.md` section, on the prompts.
- OpenAI-compatible language model client (PAPER-6): the `IChatModel` port (a streamed reply and a complete reply, with
  the tokens used) and `IChatModelFactory`, implemented by an adapter for `POST {baseUrl}/chat/completions` that works
  with any OpenAI-compatible provider. A reply cut before `[DONE]` and a provider content filter are errors, never a
  shorter reply. Failures carry a kind and the HTTP status; the body of an HTTP error, the URL and the key never appear
  in a message. Passing failures (429, 5xx, 408, network, time limit, cut or empty reply) are retried three times
  after 2, 5 and 10 seconds; refusals (400, 401, 403, 404) and filtered replies are not. Redirects are never followed.
  New dependency: `Microsoft.Extensions.Logging.Abstractions` (Infrastructure), to log retries.
- Language model settings, logic (PAPER-5, first part; the page comes after the design and the translations): the rules
  for adding, deleting and choosing models (`LlmSettings`, `LlmProviderValidator`), `LlmSettingsService` (a model is
  saved only after a successful connection test), `ILlmConnectionTester` (one try, 60 s limit, tells an unreachable
  address, a refused key, an unknown model, an invalid reply or a provider error apart), `data/settings.json` with the
  API keys encrypted by ASP.NET Core Data Protection (encryption keys in `data/keys`, a key that can no longer be read is
  reported and never used), and `IChatModelFactory.Create(provider, retryPassingFailures)`. `data/` is now ignored by
  git at any depth. New dependency: `Microsoft.AspNetCore.DataProtection.Abstractions` (Infrastructure).
- Visual identity (PAPER-16): a printed novel, black ink on white paper, one serif (EB Garamond, SIL OFL, served by the
  application). `PRODUCT.md` and `DESIGN.md` record the product and the design system; style sheets `tokens.css`,
  `base.css` and `components.css` (colors, sizes and spaces defined once, in tokens); a shared Razor layout; the components
  of the first pages (buttons, forms, alerts, list of books as a table of contents, list of characters as the cast of a
  play, chat, settings entries); and a design reference page, `/Design`, served in development only. Tests check the
  contrast of every text color (WCAG AA) from the tokens, that colors are written once, that nothing is loaded from
  outside, that nothing is animated and that reduced motion is respected. The application now serves `wwwroot`.
- Translations (PAPER-13): the interface is available in English and French. Texts live in `Resources/en.json` (the source)
  and `fr.json`, flat `key: text` pairs with `{variables}` and `.one`/`.other` plural forms, embedded in the application,
  read by a small localizer injected in every view as `T` (`@T["key"]`, `T.Format`, `T.Plural`). A missing text falls back to
  English and is logged; an invalid file stops the application at start. The language is the visitor's choice (a functional
  cookie, set by a switcher in the running head that works without JavaScript and only returns to local addresses), else the
  language of their browser, else English; `<html lang>` and `Content-Language` follow it. Tests fail for a key or a variable
  missing in a language, a key used but undefined, and any text written in a view. The home page is the first translated page.
  `CONTRIBUTING.md` explains how to add a language.
- Docker (PAPER-3): a multi-stage `Dockerfile` (SDK to build, ASP.NET runtime to run), `docker-compose.yml` and `.dockerignore`.
  `docker compose up --build` starts the application on <http://localhost:8080>. The container runs as an unprivileged user,
  keeps everything in the `/data` volume (it survives `docker compose down`), carries the examples and no secret, and has a
  health check. The port is published on `127.0.0.1` only, as the application has no sign-in.
- Open source files (PAPER-14, PAPER-18): `LICENSE` (AGPL-3.0), `CLA.md`, `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1),
  `SECURITY.md`, `ROADMAP.md`, `THIRD-PARTY-NOTICES.md`, a complete `README.md` and `CONTRIBUTING.md`, `docs/how-to-run.md`,
  `docs/how-to-test.md`, `docs/architecture.md` and six decision records in `docs/decisions/`. The examples are under CC0.
  Issue and pull request templates, Dependabot, CodeQL (active once the repository is public), and two new steps in the CI:
  a check that every dependency has a license compatible with the AGPL, and a build of the Docker image.
- End-to-end tests (PAPER-17): `tests/LivingPaper.E2ETests` drives Chromium (Playwright for .NET) against the application, started
  on a real port with a temporary data directory, and a fake OpenAI-compatible server that answers from the prompts. Four
  journeys (add a language model, analyze an EPUB made by the test, chat with streaming and a refusal of the model, an example)
  and a pass on a phone screen (no sideways scroll). A failed test keeps a screenshot and a trace, uploaded by the CI. One
  command: `dotnet test --project tests/LivingPaper.E2ETests`.

### Fixed

- The pages of a book, its character sheets and the chat (`Pages/Books`) were never committed because the `books/` rule of
  `.gitignore` also matched them on Windows; the rule is now anchored to the root.
- The tests of the web application no longer reach the limit of file watchers (inotify) of Linux machines, and the test of a
  connection cut in the middle of a reply no longer depends on timing.

[Unreleased]: https://github.com/AntoineYREM/LivingPaper/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/AntoineYREM/LivingPaper/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/AntoineYREM/LivingPaper/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/AntoineYREM/LivingPaper/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/AntoineYREM/LivingPaper/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/AntoineYREM/LivingPaper/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/AntoineYREM/LivingPaper/compare/v0.3.0...v0.4.0
[0.1.0]: https://github.com/AntoineYREM/LivingPaper/releases/tag/v0.1.0
