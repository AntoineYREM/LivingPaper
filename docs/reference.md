# Reference

Each part of the application in detail. Start with the [README](../README.md) for what it does and how to run it.

## The prompts

Every prompt sent to the AI lives in a file you can read and edit: `prompts.json` in the data directory (`./data` by
default, the `data/` volume in Docker; set `DATA_DIRECTORY` to move it). Nothing is written in the code.

- **Where:** `data/prompts.json`, created in full the first time the application starts.
- **How to edit:** open it in any text editor. Each prompt has a `description` (what it is for and which variables it
  accepts) and a `template` (the text sent to the AI, with `\n` for a new line). A variable is written between braces,
  like `{bookTitle}`. Anything else between braces, such as a JSON example, is plain text.
- **When it applies:** prompts are read again at every analysis and every chat message. No restart is needed.
- **Number of characters:** the analysis keeps 10 characters. To change that, write another number in place of
  `{maxCharacters}` in the `analysis.mergeCharacters` prompt.
- **If the file is wrong:** invalid JSON, a missing prompt, an empty prompt or an unknown variable stops the analysis
  or the chat with an error that names the file and the prompt. There is no silent fallback to the default prompts,
  and the file is never overwritten. The same error is written to the logs at startup.
- **After an update:** prompts that the new version adds are appended to your file. A prompt you edited is never
  changed. A prompt that is still exactly one of the defaults shipped earlier (you never edited it) is replaced by the
  new default, so that an improvement of a prompt reaches everyone. The chat prompt was improved this way (rules on the period,
  on the services of an assistant, on stage directions and on the language; see `evals/README.md`). To keep a prompt as it is
  while still following the defaults, change at least one character of it: it then counts as edited.
- **Back to the defaults:** delete `data/prompts.json` and restart the application. The default prompts are copied
  again.

The default prompts and the exact variables of each one are in
[`backend/src/livingpaper/persistence/prompts.default.json`](../backend/src/livingpaper/persistence/prompts.default.json).

Prompts are written in English: everything the analysis writes (book summary, character descriptions and profiles) is
in English whatever the language of the book, and the chat prompt tells the AI to answer in the language you write in. The prompt
`book.translation` writes the summary and the short descriptions once in another language of the interface, on a click on the page of
the book.

At the end of an analysis, two prompts choose what the pages of the book are drawn with: `book.scenery` (the landscape, and a color
and clothes for each character, picked from the words of the drawing kits) and `book.firstWords` (what each character says first and
three questions to ask, in French and in English). When they fail, even because of a mistake in one of these two prompts, the
analysis still succeeds: the book gets simple pictures, the log says why, and the page of the book offers **Choose the pictures** to try again.
Books analyzed before have the same button.

## Language models and your API keys

You bring your own language model: any OpenAI-compatible API (OpenRouter, OpenAI, a local server such as Ollama or LM
Studio, another vendor).

**A provider** is a name, an address and an API key (optional for a local server). The settings propose OpenRouter and
OpenAI (you paste a key), Ollama (an address, no key needed) and **Other** (a name, an address, a key). Connecting asks
the provider for its list of models (`GET {baseUrl}/models`), which proves that the address and the key work, then saves
it. **Replace the key** checks the new one the same way and keeps your models. **Delete the provider** deletes its key and
its models.

**Browse models** opens the list of a provider: search it by name, filter it (chat, vectorization, free), and press
**Keep** on the models you want (100 at most in all). A model shows what it can do, how much it can read at once (its
context) and its price **when the provider gives them**; many lists give names only. A provider that says what its models
give out (OpenRouter) lists its embedding models apart (`{baseUrl}/embeddings/models`): both lists are read, 2,000 models
at most. The list is remembered for 15 minutes; a button asks for it again. A provider with no list (some local servers)
lets you type a model name: it is kept only after a connection test succeeds. The application sends the
`llm.connectionTest` prompt of `data/prompts.json` as a chat message and checks that a usable reply comes back; if that
fails, it asks for the vector of the same text (`POST {baseUrl}/embeddings`), and one success is enough.

**Who does what** gives each use one of the kept models:

| Use | Minimum context | |
|---|---|---|
| Book analysis | 64,000 tokens | the notes of a long novel are read at once |
| Chat | 8,192 tokens | |
| Vectorization (optional, None by default) | 2,000 tokens | an embedding model; sent the test text when you choose it, and refused if it cannot answer |

A model whose context or kind the provider does not give is never refused. A choice made before a rule existed stays.

- **A model you keep** fills the uses that have no model and that it fits. An embedding model fills vectorization alone,
  after a try. A model of unknown kind is tried while a use is empty: if it refuses the chat (an HTTP refusal) and gives a
  vector, it fills vectorization alone; in every other case (too slow, unreachable) it counts as a chat model. A choice
  already made is never replaced, and removing a model leaves its uses empty.

- **Where:** `data/settings.json` holds the providers, the kept models and your choices. `data/keys/` holds the keys that encrypt your API
  keys. Both are in the data directory (`./data` by default, the `data/` volume in Docker) and both are ignored by git.
- **What is protected:** an API key is encrypted before it is written, is never sent back to your browser, never
  written to the logs and never part of a book export.
- **What is not:** in a container on Linux, the encryption keys in `data/keys/` are stored as plain files next to
  `settings.json`. The encryption therefore protects a `settings.json` that leaks on its own (shared, copied, partly
  backed up). It does not protect against someone who gets the whole data volume.
- **Back up both together.** If `data/keys/` is lost, the saved API keys can no longer be read: the settings say so
  and you replace the key of each provider.
- **From version 0.7.0 or earlier**, `settings.json` is converted: models that shared an address and a key come under one
  provider (named after the service when it is a known one, so a name you gave a model is not kept), and your choices
  stay. The first save copies the old file to `data/settings.v1.json`. To go back to the older version, rename that copy
  to `settings.json`; the copy is deleted as soon as you delete a provider or replace a key.
- **Local addresses are allowed on purpose** (`localhost`, `192.168.x.x`, `host.docker.internal`) so that local models
  work, and the application follows no redirect.

**Warning: LivingPaper is for personal use and has no authentication.** Anyone who can reach the application can use
the models and keys you saved. Do not expose it to the Internet without a reverse proxy that protects it.

## Traces of the model calls (Langfuse)

Optional, for people who want to see what the models are asked and what it costs. When `LANGFUSE_PUBLIC_KEY` and
`LANGFUSE_SECRET_KEY` are set (with `LANGFUSE_BASE_URL`), every call to a language model is sent to your Langfuse as a trace over
OpenTelemetry: the analysis of a book is one trace (a step for each part read, the merge of the characters, each profile, the
summary, the story, the plot, the saving of the passages and their indexing) and each chat reply is its own, with the
search of the passages (mode, numbers and distances; the query only when content is captured). Without the keys nothing is exported.

- **By default only metadata:** model, name of the provider, tokens, duration, time to the first piece of a streamed reply, step and
  outcome (kind of failure and HTTP status, never the message).
- **`LANGFUSE_CAPTURE_CONTENT=true`** also sends the prompts and the replies. They contain the **text of the books and of your
  conversations**: turn it on only for a Langfuse you control. The application logs a warning at start when it is on.
- The keys are never logged and the application sends nothing anywhere else.

## Your books

The home page is **My library**: your books, set like the contents of a book, each with its status. **Add a book** sends an
EPUB or a PDF (20 MB at most) and takes you to the page of the book; you can delete a book from the library.

- **The format is checked on the content of the file**, not on its name: a text file renamed `.epub` is refused.
- **A book is read as soon as you send it**, so a problem shows at once. A PDF made of pictures of pages (a scan, with
  almost no text) is refused: use the EPUB of the same book. Damaged, encrypted or protected files are refused too. An
  EPUB that unpacks to far more than a book can hold (a "zip bomb") is refused.
- **The title** is the one you type, else the one written in the file, else the name of the file. A second book with
  the same title is refused unless you tick "Replace", which deletes the earlier book, its analysis and the profiles you edited as soon as the new file is accepted, even if its analysis then fails.
- **Where it goes:** `data/books/{id}.json` holds the book (title, status, and later its summary and characters), and
  `data/uploads/{id}.txt` holds its text until the analysis has finished successfully, then it is deleted. The text of a
  book is never in the book's JSON file and never in the logs; an export holds it only as the passages below. Deleting a
  book deletes all of it, its passages included.
- **Passages** are kept only when a model for vectorization is chosen at the time of the analysis: the book, cut into
  passages of about 1,500 characters with their scenes, goes to `data/rag.db` before the text is deleted.
  Re-analyzing a book (another model, an edited prompt) means sending it again and ticking "Replace".

PDF files are read with [PdfPig](https://github.com/UglyToad/PdfPig) (Apache License 2.0, compatible with the AGPL).

## The analysis

As soon as a book is sent, it is analyzed in the background, one book at a time, so you can leave the page. The list of
the books shows where it is ("3 of 12 parts read", then "4 of 10 profiles written") and refreshes by itself (a small
script; without it, reload the page). The language model used is the one you chose for analysis in the settings.

1. **The book is read in parts** of about 40 pages (a PDF by real pages, an EPUB by about 2,000 letters a page), and the
   model notes the characters of each part and lists its scenes (what happens, and who is there).
2. **The notes are merged**: a character called by several names becomes one, and the 10 most important are kept.
   A very long book never overflows the model: past about 150,000 letters of notes, each part keeps fewer characters.
3. **One profile per character** (200 to 400 words: personality, way of speaking, relationships), **a short summary of the
   atmosphere** (era, place, tone) and **the story of the whole book, scene by scene** are written. The story takes between 800
   and 3,000 words, more for a longer book (a story that goes over is asked again, shorter; one still too long for the book file, 24,000 letters, has its
   longest scenes shortened: none is dropped and the end is kept), and says who is present in each scene. If the model's content filter refused a part,
   or it gave no scenes for it, the story is **partial**: it is written from the other parts.
4. **A short summary of the plot** (300 to 500 words, ending included) is written from the story. A book with no story has
   none, and a summary refused by the content filter is left out. The chat uses it with the passages of an indexed book.

**With a model for vectorization** (see the settings), each part is sent to the model as numbered passages (`[P12]`), and the
model says which passages each scene covers (`analysis.passageRanges`, added to `analysis.readPart`). The passages are then
kept in `data/rag.db`, each with its scenes and who is there. A range that cannot be followed is ignored: the passage is
kept without scene. A prompt `analysis.readPart` that you edited has no `{passageRanges}`: add it to get the scenes of the
passages.

**Indexing** is the last step of such an analysis: each passage, under a header that tells its scene and who is there, is
turned into a vector by the model for vectorization (16 passages a call). The analysis shows how far it is, and the tokens
are shown with the others. If it fails, the analysis still succeeds and the passages are kept. The page of a book then says
where its passages are, while a model for vectorization is chosen:

| The page says | What to do |
|---|---|
| Indexed, with the name of the model | Nothing |
| Not indexed yet, with the reason of the failure | **Retry indexing** |
| To be re-indexed (you chose another model) | **Re-index**; nothing is recomputed by itself |
| Checking the vectors of the file (just after an import) | Wait: the page refreshes by itself |
| The vectors are not checked yet (imported with no model chosen, or the model could not be reached) | **Index the passages** or **Retry indexing** |
| To be re-indexed (the vectors that came with the book are not those your model makes) | **Re-index** |
| No passages (analyzed without a model for vectorization, or imported without them) | Send the book again with "Replace" |

An indexing asked from the page runs in the background; the book can be read and its characters chatted with meanwhile.
An **example** shipped with passages shows the same box and an **Index the passages** button: the vectors it comes with are
used when your model makes the same ones, else new ones are computed. The example itself is never changed.

Everything the analysis writes is in English, whatever the language of the book. The prompts are in `data/prompts.json`.

- **If it fails** (provider down, wrong key, unreadable replies), the book says why and offers **Retry**: every step that
  succeeded is saved in `data/books/{id}.steps.json`, so the retry resumes where it stopped and does not pay for the
  steps already done. A reply that is not the JSON asked for is asked again twice, then the analysis stops with a clear
  error: nothing is invented to hide it.
- **A reply far too long** is stopped, and the analysis with it: a line of the stream over 1 MB, a text over 1,000,000
  characters, or a reply that takes more than 30 minutes. It is not asked again by itself. The same limits apply to the chat.
- **A restart** loses nothing: the books that were waiting start again by themselves, and a book that was running is shown
  as interrupted, with Retry. A running analysis that has not moved for 10 minutes is shown as interrupted too.
- **The content filter** of some providers refuses passages of dark books. That part is read again with simpler notes; if
  it is refused again it is left out, and the book says how many parts were.
- **At the end** the page shows the number of characters, the model, the duration and the tokens used. The steps and the
  stored text of the book are then deleted.
- **Two settings** for the environment: `ANALYSIS_PAGES_PER_PART` (default 40; lower it for a model with a small context
  window) and `ANALYSIS_PARALLEL_CALLS` (default 3; set 1 for a small local server or a provider with strict limits).
  A value that is not a whole number in range stops the application at start.

## The page of a book and the sheets of its characters

The page of a book (`/books/{id}`, where the id is the slug of its title: `/books/cyrano-de-bergerac`) shows, once the analysis is done, the summary of its atmosphere, a warning that characters
know the whole book (**spoilers**), and the characters, the most important first. While the analysis runs it shows the
progress and, with JavaScript, opens on the characters by itself when it ends; a failed or interrupted analysis shows why,
with **Retry**.

Each character has a **sheet**: a short description and a personality profile, which you can **edit** and save. Name, short
description and profile are validated on the server (100, 600 and 4,000 characters at most; a name must differ from the other
characters of the book). The chat always uses the texts saved here, so a sheet you correct is the sheet the character plays.
A sheet can only be edited once the analysis of its book is done.

Everything works without JavaScript except the chat; the script only refreshes the progress.

## The chat

From a character's sheet or card, **Chat with ...** opens a conversation with the character, played by the language model you
chose for the chat in the settings. The character speaks in the first person, in short messages like text messages (no
described gestures, no formatting), stays in its role, never says it is an AI, and **answers in the language of your last
message**. Asked for a fact of its story that it was not given, it is told to say that it does not remember and to ask for a
more precise question, rather than make one up. The reply is shown as it is written. If the model fails, the error is shown
in the window and your message goes back into the field. A reply far too long is stopped in the same way (the limits are
those of the analysis, above).

- **Personal mode: nothing is stored.** The conversation lives in the page and disappears when you leave it. The browser sends
  the whole conversation with each message; only the last 20 messages go to the model.
- **Platform mode:** a visitor conversation is stored (no time limit). A line under the chat says conversations are kept and
  may be read by the admin. The owner can reopen it and continue. The admin lists conversations at `/admin/conversations`.
- **Limits**, checked on the server (a request that breaks them is refused with 400): at most 100 messages, 4,000 characters a
  message, roles `user` and `assistant` only, the last message being yours.
- **The prompt** is `chat.system` in `data/prompts.json` (in English, with the book, the name and the profile of the character
  as saved on its sheet). The character also knows **the story of the book**, scene by scene, from the beginning to the end
  (spoilers included): the prompt `chat.story` gives it, where `{story}` stands in `chat.system`, and it is left out for a book
  analyzed before the story existed. The character speaks of the scenes where it is present as its own memories. The text of the messages and of the replies is never written to the logs.
- **With an indexed book** (a model for vectorization is chosen and made its vectors), the character gets, in place of the
  whole story, the **short summary of the plot** and the **passages that answer your message** (4 by default, `RAG_PASSAGES`),
  in the order of the book, each under its scene and who is present: the character speaks of those it lived as memories
  (prompts `chat.passages`, `chat.searchQuery`). Two searches are made: one with your message and the ones just
  before it, for one passage, and one with your message alone, for the others. The chat model can write a single search instead (`RAG_QUERY_MODE`, see [how to run](how-to-run.md)), and if it cannot, the last
  messages are searched. If the passages cannot be searched, the reply uses the whole story. A short line under the reply says so. A book not indexed, or indexed with another
  model, chats with the whole story, with no notice. Plan a context of at least 8,192 tokens for the chat model.
- **The chat needs JavaScript** (the reply streams in as NDJSON lines through `fetch`); without it the chat buttons are hidden.
  With no model chosen for the chat, the page says so and links to the settings.

## The examples

The **Examples** page shows public-domain books that are already analyzed: you can read the
summary and the sheets without a key, and chat with the characters once a model is chosen for the chat. Examples are read only: they cannot be
edited, retried or deleted. **Add to my library** copies one into your library (a book titled the same as one you already have is
refused), where you can edit its sheets like any other book.

Three books come with the application, in English, from [Project Gutenberg](https://www.gutenberg.org/) (its own presentation
text and licence removed before the analysis): *Alice's Adventures in Wonderland* (ebook 11), *Cyrano de Bergerac* (ebook 1254,
translated by Gladys Thomas and Mary F. Guillemard) and *Madame Bovary* (ebook 2413, translated by Eleanor Marx-Aveling). Each
holds its passages and their vectors, made with `bge-m3`: with that model for vectorization, **Index the passages** computes
nothing but one test.

They are the files of the `examples/` folder, in the format of a book of the library, checked like an imported book when the
application starts: an example that is not valid is ignored, with a warning in the logs. `EXAMPLES_DIRECTORY` points to another
folder. See `CONTRIBUTING.md` to propose one.

## Exporting and importing a book

**Export** (on the page of an analyzed book, and in the library) downloads the book as a `.json` file: its title, its summary,
its characters and their sheets (the edits you made included), and how it was analyzed (model, tokens, dates). It is the same
format as the files of `data/books/` and of the examples. It holds no API key, no setting and no path of your machine: the
file is built field by field from the book, so nothing else can get in.

**A book with passages is exported with them** (there is nothing to tick), so the file then **holds the text of the book**,
which may be protected by copyright: the page and the library say so next to the button. It also holds the vectors and the name
and size of the model that made them (`passageIndex`: each vector is written in base64, as 32-bit little-endian floats). For a
long novel with `bge-m3` this makes a file of about 4 MB, instead of about 50 KB. A file over 30 MB could not be imported: the
export then leaves the vectors out (and the passages if that is not enough), and the page of the book says it.

**Import** (`/import`, from the library) adds an analyzed book from such a file, on this installation or another one. The file is
untrusted input and is checked before anything is kept: at most 30 MB with passages (1 MB for the rest of the book, or for a file
without passages), valid JSON of the shape of a book, a known `schemaVersion`
(a file from a newer LivingPaper is refused with its own message), required fields, numbers in range, texts no longer than the
limits of the analysis, sheets that follow the rules of a sheet (names distinct, no control characters). Only a book whose
analysis is done, with at least one character, can be imported, and nothing is analyzed.

- **The address of the file is kept** when it is free, so importing a file again updates the same book. If a book of your
  library already has that identifier or the same title, the import is refused with an explanation; **tick "Replace" and choose
  the file again** to confirm: the old book, its analysis and its edited sheets are then deleted. A file whose identifier is that of
  an example, or that comes from before the readable addresses (0.3.0), gets the address of its title, so the example stays where it is.
- A file you export and import again gives the same book.
- **A file that is far too large** to be read at all (here, or a book on "Add a book") brings the form back with the limit.
- **Passages and vectors are checked like the rest**: numbers in order, lengths, names, the number and size of the vectors,
  finite values. A file with anything wrong is refused whole, and the message names the field.
- **Vectors are used only after a check**, made in the background just after the import: the model chosen for vectorization must
  have the same name (a `:latest` suffix is ignored) and make, for the first passage, a vector of the same size and nearly the
  same direction (cosine similarity of at least 0.99). Else the book is to be re-indexed, when you ask. With no model for
  vectorization, the passages and vectors are kept, and checked when you press **Index the passages**.
- Where passages cannot be kept (SQLite or its extension cannot be loaded, or `rag.db` cannot be used), the book is imported
  without them, and the page says so.
- **Add to my library** on an example keeps its passages in the same way.

