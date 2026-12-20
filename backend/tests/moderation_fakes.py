"""Fakes of the moderation port: no test calls OpenAI."""

from livingpaper.application.moderation import Judgement


class AllowingModerator:
    """Visitor chat stays available; every message is allowed."""

    def __init__(self) -> None:
        self.seen: list[str] = []

    def ready(self) -> bool:
        return True

    async def judge(self, text: str) -> Judgement:
        self.seen.append(text)
        return Judgement(blocked=False, categories=(), failed=False)


class BlockingModerator:
    """Blocks when the text holds one of the given fragments."""

    def __init__(self, fragments: tuple[str, ...] = ("BLOCK-ME",), categories: tuple[str, ...] = ("self-harm",)) -> None:
        self.fragments = fragments
        self.categories = categories
        self.seen: list[str] = []

    def ready(self) -> bool:
        return True

    async def judge(self, text: str) -> Judgement:
        self.seen.append(text)
        if any(fragment in text for fragment in self.fragments):
            return Judgement(blocked=True, categories=self.categories, failed=False)
        return Judgement(blocked=False, categories=(), failed=False)


class FailingModerator:
    def ready(self) -> bool:
        return True

    async def judge(self, text: str) -> Judgement:
        _ = text
        return Judgement(blocked=False, categories=(), failed=True)


class UnavailableModerator:
    def ready(self) -> bool:
        return False

    async def judge(self, text: str) -> Judgement:
        _ = text
        return Judgement(blocked=False, categories=(), failed=True)
