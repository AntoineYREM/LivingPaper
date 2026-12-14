"""The judge (JudgePrompt, JudgeVerdict and ModelJudge in .NET): a language model that grades one reply from 1 to 5 with the prompt of
evals/judge.json (the role) or evals/accuracy-judge.json (the facts). It is told who the character is, what the user wrote and what the
character answered, and the expected answer when its template asks for it; never the prompt the character received."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

from livingpaper.application.chat_models import ChatFailureKind, ChatMessage, ChatModelFactory, ChatProviderError, UsageMeter
from livingpaper.application.tracing import Tracing, traced
from livingpaper.domain.providers import LlmProvider
from livingpaper.evals.files import EvalError, cut, is_blank, read_json_file, text_of, whole_of
from livingpaper.evals.questions import EvalQuestion

MAX_FILE_BYTES = 262_144
MAX_REASON_LENGTH = 500
MAX_RAW_ANSWER_LENGTH = 2000
_VARIABLES = ("characterName", "bookTitle", "question", "reply")
_EXPECTED_ANSWER = "{expectedAnswer}"
_PLACEHOLDER = re.compile(r"\{(characterName|bookTitle|question|reply|expectedAnswer)\}")


@dataclass(frozen=True)
class JudgePrompt:
    version: str
    score_name: str
    template: str

    @property
    def needs_expected_answer(self) -> bool:
        """A judge that grades against an expected answer: every question must then give one."""
        return _EXPECTED_ANSWER in self.template

    def render_question(self, character_name: str, book_title: str, question: EvalQuestion, reply: str) -> str:
        asked = question.input
        if question.conversation is not None:
            earlier = "\n".join(
                f"{character_name if turn.from_character else 'User'}: {turn.content}" for turn in question.conversation
            )
            asked = f"Earlier in the conversation:\n{earlier}\n\nNow the user asks:\n{question.input}"
        return self.render(character_name, book_title, asked, reply, question.expected_output)

    def render(self, character_name: str, book_title: str, question: str, reply: str, expected_answer: str = "") -> str:
        """One pass over the template: a placeholder written inside a reply is text to grade, it is not filled in again."""
        values = {
            "characterName": character_name,
            "bookTitle": book_title,
            "question": question,
            "reply": reply,
            "expectedAnswer": expected_answer,
        }
        return _PLACEHOLDER.sub(lambda match: values[match.group(1)], self.template)


def read_judge_prompt(path: Path) -> JudgePrompt:
    name = path.name
    content = read_json_file(path, "judge file", MAX_FILE_BYTES)
    if whole_of(content, "schemaVersion") != 1:
        raise EvalError(f'The judge file {name} must have "schemaVersion": 1.')
    version, score_name, template = text_of(content, "version"), text_of(content, "scoreName"), text_of(content, "template")
    if is_blank(version) or is_blank(score_name) or is_blank(template) or template is None:
        raise EvalError(f"The judge file {name} needs a version, a scoreName and a template.")
    missing = [variable for variable in _VARIABLES if "{" + variable + "}" not in template]
    if missing:
        raise EvalError(
            f"The template of the judge file {name} must use {', '.join('{' + variable + '}' for variable in missing)}."
        )
    return JudgePrompt((version or "").strip(), (score_name or "").strip(), template)


@dataclass(frozen=True)
class JudgeVerdict:
    score: int
    reason: str


def parse_verdict(text: str | None) -> JudgeVerdict | None:
    """Models often wrap the JSON in a code fence or a sentence, so the object is looked for between the first "{" and the last "}".
    None when there is no usable score: the caller records a failure, never a guessed grade."""
    if is_blank(text) or text is None:
        return None
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        root = json.loads(text[start : end + 1])
    except ValueError:
        return None
    if not isinstance(root, dict):
        return None
    score = root.get("score")
    if isinstance(score, bool) or not isinstance(score, int | float) or score != int(score) or not 1 <= score <= 5:
        return None
    reason = root.get("reason")
    reason = reason.strip() if isinstance(reason, str) else ""
    return JudgeVerdict(int(score), cut(reason, MAX_REASON_LENGTH))


class JudgeError(Exception):
    """The judge could not grade a reply. code is a short stable word (invalid-verdict, content-filtered, model-error) and nothing
    else: never what the provider answered. raw_answer is set only for invalid-verdict: what the judge wrote instead of a grade, cut
    short, for the run file; it is never put in the message or in a log."""

    def __init__(self, code: str, raw_answer: str | None = None) -> None:
        super().__init__(f"The judgement failed: {code}.")
        self.code = code
        self.raw_answer = cut(raw_answer, MAX_RAW_ANSWER_LENGTH) if raw_answer is not None else None


class ModelJudge:
    """A model that cannot be reached, a content filter or an answer that is not a grade are failures of the judge, never a made-up
    score. Its calls are counted in usage and traced under the try (the trace "character-eval")."""

    def __init__(
        self,
        models: ChatModelFactory,
        provider: LlmProvider,
        prompt: JudgePrompt,
        character_name: str,
        book_title: str,
        usage: UsageMeter,
        tracing: Tracing,
    ) -> None:
        self.models = models
        self.provider = provider
        self.prompt = prompt
        self.character_name = character_name
        self.book_title = book_title
        self.usage = usage
        self.tracing = tracing

    async def grade(self, question: EvalQuestion, reply: str) -> JudgeVerdict:
        message = ChatMessage("user", self.prompt.render_question(self.character_name, self.book_title, question, reply))
        model = self.models.create(self.provider)
        try:
            answer = await traced(self.tracing.config("judge"), lambda: model.complete([message], self.usage))
        except ChatProviderError as error:
            raise JudgeError("content-filtered" if error.kind == ChatFailureKind.CONTENT_FILTERED else "model-error") from None
        except ValueError:
            raise JudgeError("model-error") from None
        verdict = parse_verdict(answer)
        if verdict is None:
            raise JudgeError("invalid-verdict", answer)
        return verdict
