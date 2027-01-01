# Architecture decision records

Short notes that say **why** a choice was made, so that nobody has to guess, and so that a change of mind is a conscious one.
To add one, copy the shape of an existing note (status, context, decision, consequences), give it the next number, and add it
to this list. A decision is never rewritten: a later note replaces it and says so.

| # | Decision | Status |
|---|---|---|
| [0001](0001-json-files-instead-of-a-database.md) | JSON files instead of a database | Accepted; a database added for accounts and conversations by 0014 |
| [0002](0002-openai-compatible-language-models.md) | Any OpenAI-compatible language model | Accepted |
| [0003](0003-editable-prompts.md) | Prompts live in a file the user can edit | Accepted |
| [0004](0004-no-authentication-in-v0.md) | No authentication in version 0 | Superseded by 0014 (still true in personal mode) |
| [0005](0005-english-for-data-and-prompts.md) | English for the data and the prompts, the user's language for the chat | Accepted |
| [0006](0006-agpl-and-cla.md) | AGPL-3.0 and a contributor license agreement | Accepted |
| [0007](0007-story-of-the-book-scene-by-scene.md) | The characters know the story of the book, scene by scene | Accepted |
| [0008](0008-readable-book-addresses.md) | The address of a book is the slug of its title | Accepted |
| [0009](0009-langfuse-tracing-over-opentelemetry.md) | Traces of the model calls go to Langfuse over OpenTelemetry, off by default | Accepted; the way it is sent replaced by 0013 |
| [0010](0010-character-evaluation-with-an-llm-judge.md) | Characters are evaluated by a command-line tool with an LLM judge, set up by code | Accepted |
| [0011](0011-passages-of-the-book-in-the-chat.md) | Passages of the book in the chat, found by vector search (optional) | Accepted |
| [0012](0012-providers-and-their-models.md) | A provider is connected once; the models kept from it serve the three uses | Accepted |
| [0013](0013-move-to-python.md) | The server is written in Python (FastAPI, Jinja2, LangChain, LangGraph) | Accepted |
| [0014](0014-personal-and-platform-modes.md) | Two modes: personal without sign-in (default), platform with accounts | Accepted |
| [0015](0015-second-sort-of-the-passages-with-jev.md) | A decision model can sort the passages found, and fewer are given (optional) | Accepted |
