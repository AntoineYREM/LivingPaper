# 0012. Providers, then the models kept from them

**Status:** accepted

## Context

Each language model carried its own name, address and key, and was added in two steps. Using three models of one service
meant typing its address and key three times, and a long list of models could not be searched. Some services list their
embedding models apart, so those could not be picked at all.

## Decision

- A **provider** (name, address, key) is saved once, after its list of models proved it. **Kept models** belong to it, and
  the three uses (analysis, chat, vectorization) point to a kept model. The application still calls one thing: an address,
  a key and a model.
- Each use has a **minimum context**, applied only when the provider gives the context.
- `data/settings.json` moves to `schemaVersion` 2. Version 1 is converted on reading; the file is copied before it is first
  replaced.
- The list of a provider is remembered in memory for 15 minutes, so that searching it asks the provider once.

## Consequences

- A key can be replaced without losing the models.
- A name the user gave a model in version 1 is lost when its address is a known service.
- An older version of the application cannot read the new file: the copy `settings.v1.json` is the way back, kept only
  while it holds no key the user removed.
