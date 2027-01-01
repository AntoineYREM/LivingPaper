# Jev as a second sort of the passages

Measured on 29 December 2026 for [decision 0015](../../docs/decisions/0015-second-sort-of-the-passages-with-jev.md). The results are
in the README of the repository; here is how they were made.

- **Questions:** `evals/<book>/factual*.json`, `new-subject*.json` and `follow-up*.json` (134). Each gives a phrase of the book
  that holds the answer: "right passage given" means that phrase is in a passage given.
- **Passages:** those of `examples/*.json`, vectors `bge-m3`. `rerank.py` reproduces the two searches of the application.
- **Jev:** `typesafe/jev-1.16`, one `noul` question per passage.
- **Replies:** `answers.py` runs the chat of the application with the default prompts, only the passages differ. Character:
  `deepseek/deepseek-v4.1-flash`. Judge: `anthropic/claude-haiku-5.5` with `evals/accuracy-judge.json`.
- **Results:** `results/` (`jev-rerank-*.json`: passages, scores, tokens, cost; `jev-answers.json`: every reply, grade and reason).

From `backend/`, with `OPENROUTER_API_KEY` in `.env` (a new run writes to `evals/runs/`):

```bash
uv run python ../evals/jev/rerank.py --book bovary --set factual
uv run python ../evals/jev/rerank.py --book bovary --set new-subject --split
uv run python ../evals/jev/answers.py      # after rerank.py on the three books and the three sets
```

## Limits

- One try a question, one character model, one judge, not checked against a person. It was seen wrong at least once.
- The questions were written from passages of the books, which favors any search.
- The prompt `chat.rerank` of the application also names the book, which the measured question did not.
