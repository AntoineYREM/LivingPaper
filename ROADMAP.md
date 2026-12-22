# Roadmap

What exists, what is next, and what is not planned. Open tasks are in the GitHub issues (`good first issue` and
`help wanted` mark the ones open to contributions).

## Current version

Personal mode (the default): one person, no sign-in.

- Add an LLM (any OpenAI-compatible API): get the models of the provider, choose one in the list; choose one for the analysis and one for the chat.
- Add a book (EPUB or PDF); background analysis: summary and the 10 main characters with a personality profile.
- My library, editable sheets, export and import of a book as a JSON file.
- Examples: public-domain books already analyzed, readable without a key (chatting needs a model).
- Chat with a character, streamed, in the language of the user. Conversations are not stored.
- Interface in French and English, with a language switch (see `LANGUAGES`).
- Docker image and `docker compose up`.

Platform mode (`MODE=platform`): admin sign-in with a second factor, a public offer of 3 featured characters, visitor
chat within budgets, stored conversations, a kill switch, teachers, classes, students and a teacher dashboard. See
[docs/specs/platform.md](docs/specs/platform.md).

## Next

- **Public visitor accounts**: an e-mail and password so a visitor finds and continues past conversations, with an
  invitation after 5 messages. Its own ticket, not created yet.
- **PAPER-150, production**: the owner's VPS, SQL Server closed to the Internet, automatic deployment, nightly backups,
  the rest of the privacy page, and a legal notice.

## Possible next steps

Nothing here is promised or dated; it is what the project thinks about.

- **Spoiler-free mode**: characters and chat that know the book only up to a chapter.
- **Saved conversations in personal mode** (today a conversation disappears when the page closes).
- **Scanned PDFs** (OCR).
- **In-app reading** of the book next to the chat.
- **Portraits** of the characters, a group image.
- **More languages** for the interface (a translation is one JSON file, see `CONTRIBUTING.md`).
- **More examples** (public-domain books, see `CONTRIBUTING.md`).
- **Personality profiles in French**: the summaries and short descriptions already have a kept translation.

## Not planned

- A hosted service run by the project. LivingPaper is self-hosted: you bring your own key.
- Storing books or their text on a server other than yours.
