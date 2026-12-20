"""Fakes of the moderation port: no test calls OpenAI."""

from livingpaper.application.moderation import Judgement


class AllowingModerator:
    """Visitor chat stays available; every message is allowed."""

    def __init__(self) -> None:
        self.seen: list[str] = []
        self.calls: list[tuple[str, ...]] = []

    def ready(self) -> bool:
        return True

    async def judge(self, text: str) -> Judgement:
        judged = await self.judge_many((text,))
        return judged[0]

    async def judge_many(self, texts: tuple[str, ...] | list[str]) -> tuple[Judgement, ...]:
        batch = tuple(texts)
        self.calls.append(batch)
        self.seen.extend(batch)
        return tuple(Judgement(blocked=False, categories=(), failed=False) for _ in batch)


class BlockingModerator:
    """Blocks when the text holds one of the given fragments."""

    def __init__(self, fragments: tuple[str, ...] = ("BLOCK-ME",), categories: tuple[str, ...] = ("self-harm",)) -> None:
        self.fragments = fragments
        self.categories = categories
        self.seen: list[str] = []
        self.calls: list[tuple[str, ...]] = []

    def ready(self) -> bool:
        return True

    async def judge(self, text: str) -> Judgement:
        judged = await self.judge_many((text,))
        return judged[0]

    async def judge_many(self, texts: tuple[str, ...] | list[str]) -> tuple[Judgement, ...]:
        batch = tuple(texts)
        self.calls.append(batch)
        results: list[Judgement] = []
        for text in batch:
            self.seen.append(text)
            if any(fragment in text for fragment in self.fragments):
                results.append(Judgement(blocked=True, categories=self.categories, failed=False))
            else:
                results.append(Judgement(blocked=False, categories=(), failed=False))
        return tuple(results)


class FailingModerator:
    def ready(self) -> bool:
        return True

    async def judge(self, text: str) -> Judgement:
        judged = await self.judge_many((text,))
        return judged[0]

    async def judge_many(self, texts: tuple[str, ...] | list[str]) -> tuple[Judgement, ...]:
        return tuple(Judgement(blocked=False, categories=(), failed=True) for _ in texts)


class FailThenBlockModerator:
    """Fails on 'Hello', then blocks a later harmful message."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    def ready(self) -> bool:
        return True

    async def judge(self, text: str) -> Judgement:
        judged = await self.judge_many((text,))
        return judged[0]

    async def judge_many(self, texts: tuple[str, ...] | list[str]) -> tuple[Judgement, ...]:
        results: list[Judgement] = []
        for text in texts:
            self.seen.append(text)
            if text == "Hello":
                results.append(Judgement(blocked=False, categories=(), failed=True))
            elif "BLOCK-ME" in text:
                results.append(Judgement(blocked=True, categories=("self-harm",), failed=False))
            else:
                results.append(Judgement(blocked=False, categories=(), failed=False))
        return tuple(results)


class UnavailableModerator:
    def ready(self) -> bool:
        return False

    async def judge(self, text: str) -> Judgement:
        judged = await self.judge_many((text,))
        return judged[0]

    async def judge_many(self, texts: tuple[str, ...] | list[str]) -> tuple[Judgement, ...]:
        _ = texts
        return (Judgement(blocked=False, categories=(), failed=True),)
