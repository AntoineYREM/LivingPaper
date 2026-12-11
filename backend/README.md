# LivingPaper backend (Python)

The LivingPaper server, in Python since 0.9.0 (FastAPI, Jinja2, LangChain, LangGraph). See `docs/how-to-run.md`,
`docs/how-to-test.md` and `docs/python-backend.md` at the root of the repository.

```bash
uv sync                  # install the dependencies
uv run pytest            # run the tests
uv run ruff check        # style
uv run mypy              # types
uv run livingpaper       # start the application (http://127.0.0.1:8080)
uv run livingpaper-evals # evaluate the characters (docs/evals.md)
```
