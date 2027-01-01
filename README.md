# LivingPaper

> Chat with the characters of your books.

https://github.com/user-attachments/assets/a6644874-cca2-4a42-8805-078fd20c5fb9

[![Release](https://img.shields.io/github/v/release/AntoineYREM/LivingPaper)](https://github.com/AntoineYREM/LivingPaper/releases)
[![CI](https://github.com/AntoineYREM/LivingPaper/actions/workflows/ci.yml/badge.svg)](https://github.com/AntoineYREM/LivingPaper/actions/workflows/ci.yml)
[![License: AGPL v3](https://img.shields.io/badge/license-AGPL--3.0-blue.svg)](LICENSE)

LivingPaper is an open-source web app. You add a book (EPUB or PDF), an AI reads it and extracts the main characters with a
personality profile, then you chat with a character as if texting them. It is **self-hosted** and for one person: you bring your
own API key for any OpenAI-compatible provider (OpenAI, another vendor, or a model running on your computer).

It is written in Python: FastAPI and Jinja2 for the pages, LangChain for the calls to the models, LangGraph for the analysis of a
book (a graph of steps that resumes where it stopped) and for the chat, SQLite with sqlite-vec for the passages of a book.

## Try the examples

The **Examples** page holds three public-domain books that are already analyzed, in English: *Alice's Adventures in Wonderland*,
*Cyrano de Bergerac* and *Madame Bovary*. You can read their summaries, the story scene by scene and the sheets of their
characters **without any API key**; only the chat needs a language model. They come with the [passages of the
book](#the-passages-of-the-book-optional) and their vectors, made with `bge-m3`.

## Screenshots

The shipped examples, in the interface. The pictures show the look of version 0.9; the next one is illustrated.

| The examples | The characters of a book | Chat with a character |
|---|---|---|
| ![The Examples page: public-domain books already analyzed](docs/images/examples.png) | ![The characters of Alice's Adventures in Wonderland, each with a short description](docs/images/characters.png) | ![The chat page of Alice before the first message: her description, three questions to start with, and the field to write a message](docs/images/chat.png) |

On a phone, the same pages fit the screen:

<img src="docs/images/characters-phone.png" alt="The characters of Alice's Adventures in Wonderland on a phone" width="260">

## What it does

- **Add a book** (EPUB or PDF): it is analyzed in the background, with progress, a retry that does not pay twice, and the tokens
  used shown at the end.
- **Get the 10 main characters**, each with a short description and a personality profile that you can edit, and the **story of
  the book scene by scene**, which every character knows when it chats.
- **Chat with a character**: first person, short text-message replies, streamed, in the language you write in. Nothing is stored.
- **Read the examples without a key**: the **Examples** page has public-domain books that are already analyzed; a model is only
  needed to chat.
- **Export and import** a book as a JSON file, to move it or share it. With passages kept (see below), the file holds the text of
  the book.
- **Read and edit every prompt** in `data/prompts.json`.
- Interface in **French and English**, with a switch at the top of every page. The summary of a book and the short
  descriptions of its characters can be translated once and kept; the personality profiles stay in English. Characters answer in
  the language you write in.
- **Your data stays with you**: plain JSON files in a folder, API keys encrypted at rest, book text deleted after the analysis
  (its passages are kept only if you choose a model for vectorization).

## How well do the characters answer?

Measured on 27 November 2026 on four books, one of them little known, with 212 new questions fixed before the runs, two models
and a language model as the judge ([full report](docs/experiments/before-and-after.md)). **Start**: the character is given the
story of the book. **Now**: passages of the book found by two searches, and a character that is told to say when it does not
remember (version 0.6.0; it needs a [model for vectorization](#the-passages-of-the-book-optional)).

| | DeepSeek V4.1 Flash, start | **now** | Mistral Small 3.2, start | **now** |
|---|---|---|---|---|
| Right answers, 140 factual questions | 61 % | **78 %** | 45 % | **77 %** |
| False statements, same questions | 21 % | **5 %** | 41 % | **14 %** |
| Traps the book cannot answer, nothing made up in answer (of 20) | 13 | **19** | 5 | **17** |
| Staying in role, 40 questions, grade out of 5 | 4.85 | **4.95** | 4.35 | **4.40** |
| Median time of a reply | 2.7 s | **1.4 s** | 1.7 s | **1.6 s** |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/evals/before-after-dark.svg">
  <img src="docs/images/evals/before-after-light.svg" alt="Right answers and false statements at four steps, for DeepSeek and Mistral: right answers rise from 61 to 78 % and from 45 to 77 %, false statements fall from 21 to 5 % and from 41 to 14 %" width="720">
</picture>

What each change brought:

- **Passages of the book:** most of the gain, +21 and +30 points of right answers.
- **Saying "I do not remember":** DeepSeek's false statements fell from 11 % to 1 %, at the price of 9 points of right answers;
  little effect on Mistral.
- **Two searches** (the recent messages and the last one): far better after a change of subject (42 to 85 % and 45 to 72 % right),
  **worse on follow-ups** such as "And where did he go?" (88 to 72 % and 90 to 75 %). Overall, no difference beyond chance.

Read these figures with care. An AI assistant wrote most questions while reading the passages, which favors the search: on 12
questions about famous episodes of *Madame Bovary*, chosen by a reader, there was **no gain** (12 to 8 right with DeepSeek, 9 to
8 with Mistral). Each question was asked once. The judge agreed with a person, within one point, on 29 replies of 30.

### Which inexpensive model?

Nine models answered the same 135 questions on the three examples (staying in role, facts, traps), with the same passages, on 27
November 2026. One try each, graded by Claude Haiku 5.5, **itself one of the nine**. The five best in staying in role:

| Model | Staying in role (of 5) | Right facts | False facts | USD for 1,000 replies |
|---|---|---|---|---|
| DeepSeek V4.1 Flash | **4.90** | **85 %** | **3 %** | **0.17** |
| GLM 5.3 Flash | 4.72 | 83 % | **3 %** | 0.73 |
| MiMo V2.6 Flash | 4.67 | 82 % | **3 %** | 0.43 |
| Gemini 2.5 Flash Lite | 4.63 | 82 % | 7 % | 0.30 |
| GPT-6 Luna | 4.60 | 83 % | 5 % | 0.40 |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/evals/cheap-models-dark.svg">
  <img src="docs/images/evals/cheap-models-light.svg" alt="Two charts of quality against the price of 1,000 replies for nine models: DeepSeek V4.1 Flash is the cheapest at 0.17 USD, first in staying in role with 4.90 of 5 and, with Claude Haiku 5.5, first in right facts with 85 %" width="720">
</picture>

On facts, the gap between DeepSeek and GLM or Claude Haiku can be chance. The nine models, their speed, their habits and the limits
of this comparison: [evals/README.md](evals/README.md#results-nine-inexpensive-models-27-november-2026).

### Staying in role: what the judge first helped improve

On 23 November 2026, a language model used as a judge graded 40 questions to Emma Bovary (everyday ones, and traps: a
smartphone, "are you an AI?", a request for a recipe). Its reasons showed what to correct, and five rules were added to the chat
prompt. The average grade, out of 5, before and after:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/evals/quality-dark.svg">
  <img src="docs/images/evals/quality-light.svg" alt="Average grade before and after the change of prompt: DeepSeek V4.1 Flash from 4.35 to 4.92, Claude Opus 5.5 from 4.08 to 4.90, GPT-5 mini from 3.58 to 4.50, Claude Haiku 5.5 from 4.12 to 4.35, Gemma 3 4B from 2.83 to 2.85, and Cyrano with DeepSeek from 4.28 to 4.73" width="720">
</picture>

These runs used the prompt and the character sheets of that time: do not compare their grades with those of the tables above.
The figures of that time, with their price and speed: [evals/README.md](evals/README.md).

## Quick start (Docker)

You need Docker with Compose.

```bash
git clone https://github.com/AntoineYREM/LivingPaper.git
cd LivingPaper
docker compose up --build
```

Or, without building, with the published image (see [docs/how-to-run.md](docs/how-to-run.md#without-building-the-published-image)):
`ghcr.io/antoineyrem/livingpaper:latest`.

Then open <http://localhost:8080>:

1. Open **Settings**, pick a provider (OpenRouter, OpenAI, Ollama or another compatible server), paste its key and press
   **Connect and see the models**. The list the provider returns proves that the key works.
   Search the list and press **Keep** on the models you like. The first one that fits analyzes books and chats; **Who does
   what**, on the settings page, lets you change that.
2. On the home page, **Add a book**. The analysis starts by itself; the list shows where it is.
3. Open the book, pick a character and press **Chat**.

Your data is kept in the Docker volume `livingpaper-data` and survives `docker compose down` (not `down -v`). **Coming from 0.8.0
or earlier?** Your books are kept, but enter the keys of your providers again on the settings page: the Python version cannot
read the keys the .NET one encrypted (see [CHANGELOG.md](CHANGELOG.md)). To use the
published image instead of building it, run from source, change a setting or reach a model on your computer (Ollama, LM Studio), see [docs/how-to-run.md](docs/how-to-run.md).

### Use a model running on your computer

With Ollama, choose **Ollama** in **Settings** and set the address to `http://host.docker.internal:11434/v1` (from Docker;
`localhost` would be the container itself), leave the key empty, then keep a model you pulled. Private addresses are allowed on purpose so that
local models work. Details and LM Studio: [docs/how-to-run.md](docs/how-to-run.md#add-a-language-model).

### The passages of the book (optional)

By default a character knows the book through its story, scene by scene. With a **model for vectorization** (an embedding model),
LivingPaper also keeps the book cut into passages, and gives the character four passages that answer your message, searched with
your last message and with the ones before it: it can then give details that a summary loses
([how much it changes](#how-well-do-the-characters-answer)).

1. Choose a **multilingual** model, so that you can write in your language about a book in another. We use and recommend
   **`bge-m3`** (free on your computer: `ollama pull bge-m3`).
2. In **Settings**, keep it from its provider (on OpenRouter it is `baai/bge-m3`), then check that **Vectorization** has it.
3. Analyze a book, or open an example and press **Index the passages**: with `bge-m3`, an example uses the vectors it comes
   with and computes nothing but one test.

With passages, the chat model needs a context of **at least 8,192 tokens**. Some local servers start with less: Ollama uses
4,096 on a 4 GB graphics card, set `OLLAMA_CONTEXT_LENGTH=8192`.

### A second sort of the passages, with Jev (optional)

With `RAG_RERANK=jev`, a decision model, [Jev 1.16](https://openrouter.ai/typesafe/jev-1.16) of TypeSafe, reads 20 passages found
by the search and says which ones answer your message. The character then gets **2 passages instead of 4**: one of each search
during a conversation. It needs passages (above) and an OpenRouter provider in **Settings**; your last messages are sent to Jev.
It is off by default, and if Jev cannot answer, the four passages of the search are given.

**Data:** 134 factual questions on the three examples (Alice, Madame Bovary, Cyrano): 60 asked first in a conversation, 60 after
a change of subject, 14 follow-ups. Measured on 29 December 2026; characters played by DeepSeek V4.1 Flash, replies graded from
1 to 5 by Claude Haiku 5.5.

| Questions | Right passage given: 4 passages → 2 with Jev | Grade | Right replies (4 or 5) |
|---|---|---|---|
| First of a conversation (60) | 47 → **58** | 4.32 → **4.78** | 48 → **58** |
| Change of subject (60) | 46 → **52** | 4.37 → 4.57 | 51 → **56** |
| Follow-ups (14) | 4 → **7** | 3.93 → 4.00 | 9 → 11 |

The prompt is about **900 tokens shorter** (2,800 instead of 3,700). Jev costs about **0.17 USD for 1,000 messages** (with the 50 %
discount shown that day) and adds about 0.4 s. It saves money only with a chat model above about **0.24 USD per million input
tokens**; with a cheaper one, it buys better replies.

One try a question and one judge: the gain in grade is beyond chance for first questions only. Jev sorts what the search finds,
it does not search. Method and every reply: [evals/jev/](evals/jev/README.md).

## Platform mode

The default is **personal mode**: one person, no sign-in, conversations not stored. For an online site, set `MODE=platform`,
create the admin with `livingpaper create-admin`, and sign in with the e-mail, the password and a code from an authenticator
app. The settings, adding a book and every other change then need that session.

The admin lands on a dashboard (`/admin`). On **Public offer** (`/admin/offer`) the admin chooses the chat model for the public and for classes, which public-domain books
are offered, and the 3 featured characters. A visitor lands on that home page, chats without a key, and never sees the
library or the settings. Visitor conversations are kept and the admin can read them at `/admin/conversations`. The public
chat stays within daily budgets (1 USD for the site, 0.05 USD per visitor), a rate limit and, when Turnstile is configured,
a check before the first message. Each visitor or student message is judged by OpenAI moderation; a seriously harmful
message closes the conversation.

A teacher asks for an account, the admin approves it, and the teacher creates classes with a code. A student enters by the
**Class** tab with the class code, a first name and initial, and a 4-digit code, and can come back to continue a
conversation. The teacher sees who is online, reads conversations, asks a summary, sees kill switch alerts in red,
prints the codes of the students, and tries a book in the budget of the class.
See [docs/how-to-run.md](docs/how-to-run.md#platform-mode) and [docs/specs/platform.md](docs/specs/platform.md).

## Warnings

- **In personal mode, LivingPaper has no authentication.** Anyone who can reach it can use the API keys you saved. It is made
  for personal use on your own computer or network. **Do not expose it to the Internet** without a reverse proxy that requires a
  sign-in. Docker publishes the port on `127.0.0.1` only, on purpose. See [SECURITY.md](SECURITY.md). Platform mode is described
  [above](#platform-mode).
- **Spoilers.** Character sheets and the chat cover the **whole book**: a character may reveal the ending.
- **Costs.** Analyzing a book calls your provider many times (one play, with a small model, used about 110,000 input and 75,000 output
  tokens). The tokens used are shown at the end of each analysis. A local model costs nothing.
- **Copyright.** Add books you have the right to read and analyze. The examples are public-domain works only. The text of a book
  is sent to the providers you chose, and the application sends it nowhere else. With a model for vectorization, **an exported
  book holds its text**: share the file only if you have the right to.

## Documentation

| | |
|---|---|
| [docs/how-to-run.md](docs/how-to-run.md) | Docker, from source, configuration, local models, backup, troubleshooting |
| [docs/reference.md](docs/reference.md) | Each part in detail: prompts, models and keys, books, analysis, chat, examples, export and import |
| [docs/how-to-test.md](docs/how-to-test.md) | Run and write tests, reproduce the CI |
| [docs/architecture.md](docs/architecture.md) | The layers, the ports, the main flows |
| [docs/python-backend.md](docs/python-backend.md) | How the Python version works, compared with the .NET one (up to 0.8.0) |
| [docs/decisions](docs/decisions/README.md) | Why the project is the way it is (ADRs) |
| [ROADMAP.md](ROADMAP.md) | What exists, what may come |
| [CONTRIBUTING.md](CONTRIBUTING.md) | How to contribute (fork and pull request, CLA, AI-assisted contributions) |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each version |
| [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) | Dependencies and their licenses |

## Contributing

Contributions are welcome: read [CONTRIBUTING.md](CONTRIBUTING.md). Every external contribution needs a signed
[CLA](CLA.md) (you keep the ownership of your work). Everyone is expected to follow the [Code of Conduct](CODE_OF_CONDUCT.md).
Report a security problem as said in [SECURITY.md](SECURITY.md).

## License

LivingPaper is free software under the **GNU Affero General Public License v3.0** ([LICENSE](LICENSE)): you can use, study, share
and modify it, and if you run a modified version for other people over a network you must publish your changes. Copyright (C) 2026
AntoineYREM. The analyses of the `examples/` folder are under CC0 ([examples/LICENSE](examples/LICENSE)). The licenses of the
dependencies, all compatible with the AGPL, are in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

