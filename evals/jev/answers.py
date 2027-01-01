"""Are the answers better with 2 passages chosen by Jev than with the 4 passages of the application?

Each question is answered twice by the chat of the application (same prompts, same character sheet), only the passages
differ, then the accuracy judge grades both replies. Run rerank.py first: it saves which passages each method chooses.

From backend/:  uv run python ../evals/jev/answers.py [--limit N]   (N questions per file, for a try)
"""

import argparse
import asyncio
import json
import math
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from rerank import BOOKS, ROOT, api_key, load

from livingpaper.application.character_chat import CharacterChat
from livingpaper.application.chat_models import ChatMessage, UsageMeter
from livingpaper.application.passage_retriever import Retrieval
from livingpaper.application.passages import FoundPassage, PassageScene, StoredPassage
from livingpaper.application.tracing import NoTracing
from livingpaper.domain.book import BookId
from livingpaper.domain.providers import LlmProvider
from livingpaper.evals.judge import JudgeError, ModelJudge, read_judge_prompt
from livingpaper.infrastructure.langchain_models import LangChainChatModelFactory
from livingpaper.persistence.json_example_catalog import JsonExampleCatalog
from livingpaper.persistence.prompt_file import FilePromptProvider

# The judge of the earlier measures; the character was ERNIE free then.
CHARACTER_MODEL = "deepseek/deepseek-v4.1-flash"
JUDGE_MODEL = "anthropic/claude-haiku-5.5"
SETS = {"factual": "", "new-subject": "-split", "follow-up": "-split"}
METHODS = ("app", "jev")


class Chosen:
    """In place of the search: the passages of the method under test."""

    def __init__(self, passages: list[StoredPassage]) -> None:
        self.passages = passages

    async def find(self, *args: object, **kwargs: object) -> Retrieval:
        return Retrieval([FoundPassage(p, 0.0) for p in self.passages], [])


def provider(model: str, key: str) -> LlmProvider:
    return LlmProvider(model, "openrouter", "https://openrouter.ai/api/v1", key, model)


async def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int)
    options = parser.parse_args()

    key = api_key()
    character_model = provider(CHARACTER_MODEL, key)
    settings = SimpleNamespace(chat_provider=lambda: character_model)
    models = LangChainChatModelFactory(max_output_tokens=2000)
    prompts = FilePromptProvider(ROOT, ROOT / "backend/src/livingpaper/persistence/prompts.default.json")
    judge_prompt = read_judge_prompt(ROOT / "evals/accuracy-judge.json")
    catalog = JsonExampleCatalog(ROOT / "examples")
    slots = asyncio.Semaphore(4)

    jobs = []
    for name, (example, _, suffix) in BOOKS.items():
        book = catalog.get(BookId.parse(example))
        wanted = load(f"evals/{name}/factual{suffix}.json")["character"]
        character = next(c for c in book.characters if c.name == wanted)
        passages = {
            int(p["number"]): StoredPassage(
                int(p["number"]),
                p["text"],
                tuple(PassageScene(s["summary"], tuple(s["present"])) for s in p["scenes"]),
            )
            for p in load(f"examples/{example}.json")["passageIndex"]["passages"]
        }
        judge = ModelJudge(
            models, provider(JUDGE_MODEL, key), judge_prompt, character.name, book.title, UsageMeter(), NoTracing()
        )
        for set_name, split in SETS.items():
            items = load(f"evals/{name}/{set_name}{suffix}.json")["items"][: options.limit]
            chosen = {r["id"]: r for r in load(f"evals/runs/jev-rerank-{name}-{set_name}{split}.json")}
            for item in items:
                for method in METHODS:
                    numbers = chosen[item["id"]]["chosen"][method]
                    jobs.append((name, set_name, item, method, [passages[n] for n in numbers], book, character, judge))

    async def run(job: tuple) -> dict:
        name, set_name, item, method, sent, book, character, judge = job
        earlier = item.get("conversation", [])
        talk = [ChatMessage(m["role"], m["content"]) for m in earlier]
        talk.append(ChatMessage("user", item["input"]))
        question = SimpleNamespace(
            input=item["input"],
            expected_output=item["expectedOutput"],
            conversation=[SimpleNamespace(from_character=m["role"] == "assistant", content=m["content"]) for m in earlier]
            or None,
        )
        result = {"book": name, "set": set_name, "id": item["id"], "method": method, "question": item["input"],
                  "expected": item["expectedOutput"], "score": None}
        usage = SimpleNamespace(reply=UsageMeter(), search=UsageMeter(), embedding=UsageMeter(), chat_model_id=None)
        async with slots:
            try:
                chat = CharacterChat(settings, models, prompts, Chosen(sent))
                pieces = [e.value async for e in chat.reply(book, character, talk, bill=usage) if e.kind == "text"]
                result["reply"] = "".join(pieces)
                result["promptTokens"] = usage.reply.input_tokens
                verdict = await judge.grade(question, result["reply"])
                result["score"], result["reason"] = verdict.score, verdict.reason
            except JudgeError as error:
                result["error"] = error.code
            except Exception as error:  # one failed question must not lose the others
                result["error"] = type(error).__name__
        return result

    results = await asyncio.gather(*(run(job) for job in jobs))
    out = ROOT / "evals/runs/jev-answers.json"
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"{len(results)} replies, failed: {Counter(r.get('error') for r in results if r['score'] is None) or 'none'}")
    for set_name in SETS:
        rows: dict[str, dict[str, dict]] = {}
        for r in results:
            if r["set"] == set_name and r["score"] is not None:
                rows.setdefault(r["id"], {})[r["method"]] = r
        pairs = [row for row in rows.values() if len(row) == 2]
        print(f"\n{set_name}: {len(pairs)} questions graded for both")
        for method in METHODS:
            scores = [row[method]["score"] for row in pairs]
            print(f"  {method}: average {sum(scores) / len(scores):.2f}, right (4-5) {sum(s >= 4 for s in scores)}, "
                  f"partly {scores.count(3)}, without the fact {scores.count(2)}, false {scores.count(1)}, "
                  f"prompt {sum(row[method]['promptTokens'] for row in pairs) / len(pairs):.0f} tokens")
        gaps = [row["jev"]["score"] - row["app"]["score"] for row in pairs]
        mean = sum(gaps) / len(gaps)
        if len(gaps) > 1:
            half = 1.96 * math.sqrt(sum((g - mean) ** 2 for g in gaps) / (len(gaps) - 1) / len(gaps))
            print(f"  jev - app: {mean:+.2f} (95% {mean - half:+.2f} to {mean + half:+.2f}), "
                  f"better {sum(g > 0 for g in gaps)}, worse {sum(g < 0 for g in gaps)}")
    print(f"\nSaved: {out}")


if __name__ == "__main__":
    asyncio.run(main())
