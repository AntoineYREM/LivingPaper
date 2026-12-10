# LivingPaper backend (Python)

The Python version of the LivingPaper server (epic PAPER-116). It replaces the .NET code step by step; see `docs/how-to-run.md`
and `docs/how-to-test.md` at the root of the repository.

```bash
uv sync                  # install the dependencies
uv run pytest            # run the tests
uv run ruff check        # style
uv run mypy              # types
uv run livingpaper       # start the application (http://127.0.0.1:8080)
```
