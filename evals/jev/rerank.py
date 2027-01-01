"""Test of Jev as a second sort of the passages found by the search.

For each factual question on a shipped book: the passages the application would send, against the passages Jev likes
best among 20 found by vectors. With a conversation before the question, the application searches twice (recent
messages, then the last one): this is reproduced here.

From backend/:  uv run python ../evals/jev/rerank.py [--book alice|bovary|cyrano] [--set factual|new-subject|follow-up] [--split] [--check] [--limit N]
`--check` sends nothing. The run needs OPENROUTER_API_KEY in the environment or in ../.env.
"""

import argparse
import base64
import json
import math
import os
import struct
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
API = "https://openrouter.ai/api/v1"
JEV = "typesafe/jev-1.16"
EMBEDDING = "baai/bge-m3"
FOUND = 20
SIZES = (1, 2, 4)
# Folder of the questions in evals/: the example, the character and the name of the factual files.
BOOKS = {
    "alice": ("alice-s-adventures-in-wonderland", "Alice", ""),
    "bovary": ("madame-bovary", "Emma Bovary", "-en"),
    "cyrano": ("cyrano-de-bergerac", "Cyrano", ""),
}


def load(path: str) -> dict:
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def plain(text: str) -> str:
    # The book has typographic apostrophes and quotes, the questions file has straight ones.
    text = text.translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"'}))
    return " ".join(text.lower().split())


def vector(encoded: str) -> list[float]:
    raw = base64.b64decode(encoded)
    return list(struct.unpack(f"<{len(raw) // 4}f", raw))


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b)) / (math.hypot(*a) * math.hypot(*b))


def holds_answer(passage: dict, quotes: list[str]) -> bool:
    return any(plain(quote) in plain(passage["text"]) for quote in quotes)


def rank(passages: list[dict], quotes: list[str]) -> int | None:
    return next((place for place, p in enumerate(passages, 1) if holds_answer(p, quotes)), None)


def api_key() -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("OPENROUTER_API_KEY="):
                key = line.partition("=")[2].strip().strip("\"'")
    if not key:
        sys.exit("OPENROUTER_API_KEY is missing: add it to .env")
    return key


def post(path: str, body: dict, key: str) -> dict:
    request = urllib.request.Request(
        API + path,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        sys.exit(f"{path}: HTTP {error.code} {error.read(500).decode(errors='replace')}")


def app_choice(recent: list[dict], last: list[dict], count: int) -> list[dict]:
    """PassageRetriever: one passage of the recent messages, then those of the last message, never twice."""
    if not recent or count == 1:
        return last[:count]
    return merged(recent[:1], last[:count])[:count]


def merged(first: list[dict], then: list[dict]) -> list[dict]:
    return list({p["number"]: p for p in [*first, *then]}.values())


def ask_jev(character: str, conversation: list[dict], passages: list[dict], key: str) -> tuple[list[float], dict, float]:
    body = {
        "model": JEV,
        "state": {
            "conversation": conversation,
            "passages": {f"p{i}": p["text"] for i, p in enumerate(passages)},
        },
        "questions": {
            f"p{i}": {
                "type": "noul",
                "instructions": f"The user talks with {character} about the story of the novel. "
                f"Does passage p{i} contain the information that answers the last message of the user?",
            }
            for i in range(len(passages))
        },
    }
    start = time.perf_counter()
    reply = post("/decisions", body, key)
    seconds = time.perf_counter() - start
    if reply.get("truncated"):
        sys.exit("Jev read only the beginning of the passages: the request is too long")
    # A refusal or a missing answer is "not answered": it goes last.
    scores = [reply["answers"].get(f"p{i}", {}).get("noul", -1.0) for i in range(len(passages))]
    return scores, reply.get("usage", {}), seconds


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="check the data, send nothing")
    parser.add_argument("--limit", type=int, help="only the first N questions")
    parser.add_argument("--set", default="factual", help="factual, new-subject or follow-up")
    parser.add_argument("--book", default="bovary", choices=BOOKS)
    parser.add_argument("--split", action="store_true", help="10 passages of each search, Jev keeps one of each")
    options = parser.parse_args()

    example, character, suffix = BOOKS[options.book]
    passages = load(f"examples/{example}.json")["passageIndex"]["passages"]
    items = load(f"evals/{options.book}/{options.set}{suffix}.json")["items"][: options.limit]
    if options.check:
        missing = [i["id"] for i in items if not any(holds_answer(p, i["passageQuotes"]) for p in passages)]
        print(f"{len(items)} questions, {len(passages)} passages, answer not found for: {missing or 'none'}")
        return

    key = api_key()
    talks = [[*i.get("conversation", []), {"role": "user", "content": i["input"]}] for i in items]
    texts = []
    for talk in talks:
        texts.append("\n".join(m["content"][:1000] for m in talk[-4:])[:4000])
        texts.append(talk[-1]["content"][:4000])
    embedded = post("/embeddings", {"model": EMBEDDING, "input": texts}, key)
    vectors = [d["embedding"] for d in sorted(embedded["data"], key=lambda d: d["index"])]
    for p in passages:
        p["floats"] = vector(p["vector"])

    def closest(query: list[float]) -> list[dict]:
        return sorted(passages, key=lambda p: cosine(query, p["floats"]), reverse=True)[:FOUND]

    results = []
    for number, (item, talk) in enumerate(zip(items, talks)):
        last = closest(vectors[2 * number + 1])
        recent = closest(vectors[2 * number]) if len(talk) > 1 else []
        pool = merged(recent[:10], last[:10]) if options.split else merged(recent[:5], last)[:FOUND]
        scores, usage, seconds = ask_jev(character, talk, pool, key)
        resorted = [p for _, p in sorted(zip(scores, pool), key=lambda pair: -pair[0])]
        result = {
            "id": item["id"],
            "question": item["input"],
            "expected": item["expectedOutput"],
            "hitApp": {n: rank(app_choice(recent, last, n), item["passageQuotes"]) is not None for n in SIZES},
            "hitJev": {n: rank(resorted[:n], item["passageQuotes"]) is not None for n in SIZES},
            # Jev on the first 10 of the pool only, from the scores of the call of 20: an estimate.
            "hitJev10": {
                n: rank([p for p in resorted if p in pool[:10]][:n], item["passageQuotes"]) is not None for n in SIZES
            },
            "inPool": rank(pool, item["passageQuotes"]) is not None,
            "rankJev": rank(resorted, item["passageQuotes"]),
            "found": [{"number": p["number"], "score": s} for p, s in zip(pool, scores)],
            "lettersPerPassage": sum(len(p["text"]) for p in pool) / len(pool),
            "inputTokens": usage.get("input_tokens"),
            "cost": usage.get("cost"),
            "seconds": round(seconds, 2),
        }
        if options.split:
            first = next(p for p in resorted if p in recent[:10])
            second = next(p for p in resorted if p in last[:10] and p is not first)
            result["hitSplit"] = rank([first, second], item["passageQuotes"]) is not None
        jev = [first, second] if options.split else resorted[:2]
        result["chosen"] = {"app": [p["number"] for p in app_choice(recent, last, 4)], "jev": [p["number"] for p in jev]}
        results.append(result)
        print(f"{item['id']}: app 4 {result['hitApp'][4]}, Jev rank {result['rankJev']}, {result['cost']} $")

    total = len(results)
    print(f"\nAnswer among the passages given to Jev: {sum(r['inPool'] for r in results)}/{total}")
    for n in SIZES:
        counts = [sum(r[field][n] for r in results) for field in ("hitApp", "hitJev", "hitJev10")]
        print(f"{n} passage(s): app {counts[0]}, Jev on 20 {counts[1]}, Jev on 10 (estimate) {counts[2]}")
    if options.split:
        print(f"One of each search, chosen by Jev: {sum(r['hitSplit'] for r in results)}/{total}")
    print(f"Mean passage: {sum(r['lettersPerPassage'] for r in results) / total:.0f} letters")
    print(f"Jev: {sum(r['cost'] or 0 for r in results) / total:.6f} $ per question, "
          f"{sum(r['seconds'] for r in results) / total:.2f} s")

    out = ROOT / "evals" / "runs" / f"jev-rerank-{options.book}-{options.set}{'-split' if options.split else ''}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved: {out}")


if __name__ == "__main__":
    main()
