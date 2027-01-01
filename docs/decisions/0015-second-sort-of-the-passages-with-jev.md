# 0015. A second sort of the passages with a decision model

**Status:** accepted (29 December 2026). Optional, off by default. It adds to [0011](0011-passages-of-the-book-in-the-chat.md).

## Context

The vector search often finds the right passage without putting it among the four given to the character, above all when the
reader changes the subject. A decision model answers yes or no with a probability, fast and at a low price.

## Decision

With `RAG_RERANK=jev`, Jev 1.16 (TypeSafe, through OpenRouter's Decisions API) sorts 20 passages and the character gets 2. A port
of the application (`PassageReranker`) with one adapter. Any failure gives back the passages of the search.

## Consequences

- On 134 questions, the right passage is given more often and replies are graded higher, with a shorter prompt
  ([measures](../../evals/jev/README.md)).
- The last messages go to one more company, and a call is added to each message (about 0.4 s).
- The Decisions API is particular to OpenRouter: it is not an OpenAI-compatible chat call, so no other provider works.
- It saves money only with a chat model that is not very cheap.
