"""The prompts of the application and the variables each one may use. This is the contract between the code, which gives the
values, and data/prompts.json, which users may edit: a variable not listed here is refused."""

from collections.abc import Mapping
from typing import Protocol


class PromptVariables:
    BOOK_TITLE = "bookTitle"
    CHARACTER_NAME = "characterName"
    SHORT_DESCRIPTION = "shortDescription"
    PROFILE = "profile"
    MAX_CHARACTERS = "maxCharacters"
    # The number of words the story of the book may take (analysis.storySummary).
    MAX_WORDS = "maxWords"
    # The story of the book, scene by scene (chat.story), and the whole section of the chat prompt that holds it (chat.system).
    STORY_SUMMARY = "storySummary"
    PASSAGE_RANGES = "passageRanges"
    PLOT_SUMMARY = "plotSummary"
    PASSAGES = "passages"
    STORY = "story"
    LANGUAGE = "language"
    STUDENT_NAME = "studentName"
    # What the page shows as the first words of the character (chat.opening).
    OPENING = "opening"
    # The name under which a passage is given to the model that sorts them (chat.rerank).
    PASSAGE_ID = "passageId"


class PromptKeys:
    READ_PART = "analysis.readPart"
    # The notes of a part read again when the content filter refused the rich notes: only names, roles and importance.
    READ_PART_SIMPLE = "analysis.readPartSimple"
    MERGE_CHARACTERS = "analysis.mergeCharacters"
    CHARACTER_PROFILE = "analysis.characterProfile"
    BOOK_SUMMARY = "analysis.bookSummary"
    # The story of the whole book, scene by scene, from the scenes noted in every part (PAPER-53).
    STORY_SUMMARY = "analysis.storySummary"
    # Added to analysis.readPart when the passages of the book are kept: which passages each scene covers (PAPER-84).
    PASSAGE_RANGES = "analysis.passageRanges"
    # The plot of the book in a few hundred words, written from its story (PAPER-84).
    PLOT_SUMMARY = "analysis.plotSummary"
    CHAT_SYSTEM = "chat.system"
    # The section of the chat prompt that gives the story to the character; left out for a book that has no story.
    CHAT_STORY = "chat.story"
    # Takes the place of chat.story when passages of the book were found for the message (PAPER-86).
    CHAT_PASSAGES = "chat.passages"
    # Asks the chat model for the query that searches the passages (PAPER-86).
    SEARCH_QUERY = "chat.searchQuery"
    # With RAG_QUERY_MODE=tool: the description of the tool "search the passages" given to the chat model, and the section of the
    # chat prompt that takes the place of chat.story while the model decides whether to search (PAPER-124).
    # With RAG_RERANK=jev: the question asked about each passage found (decision record 0015).
    RERANK = "chat.rerank"
    SEARCH_TOOL = "chat.searchTool"
    TOOL_STORY = "chat.toolStory"
    # Added after the story when the page opened the conversation with words of the character (PAPER-170).
    CHAT_OPENING = "chat.opening"
    CONNECTION_TEST = "llm.connectionTest"
    # The summary a teacher asks of a student conversation (PAPER-155). The conversation is the user message, as data.
    TEACHER_SUMMARY = "teacher.summary"
    # The summary of a book and the descriptions of its characters in another language (PAPER-164), sent as data.
    BOOK_TRANSLATION = "book.translation"
    # The scenery of a book (PAPER-172): the landscape and the looks of its characters, then their first words. Both get the title,
    # the summary, the plot and the characters as the user message, as data.
    BOOK_SCENERY = "book.scenery"
    BOOK_FIRST_WORDS = "book.firstWords"


_V = PromptVariables
_VARIABLES: dict[str, tuple[str, ...]] = {
    PromptKeys.READ_PART: (_V.BOOK_TITLE, _V.PASSAGE_RANGES),
    PromptKeys.READ_PART_SIMPLE: (_V.BOOK_TITLE,),
    PromptKeys.MERGE_CHARACTERS: (_V.BOOK_TITLE, _V.MAX_CHARACTERS),
    PromptKeys.CHARACTER_PROFILE: (_V.BOOK_TITLE, _V.CHARACTER_NAME, _V.SHORT_DESCRIPTION),
    PromptKeys.BOOK_SUMMARY: (_V.BOOK_TITLE,),
    PromptKeys.STORY_SUMMARY: (_V.BOOK_TITLE, _V.MAX_WORDS),
    PromptKeys.PASSAGE_RANGES: (),
    PromptKeys.PLOT_SUMMARY: (_V.BOOK_TITLE, _V.MAX_WORDS),
    PromptKeys.CHAT_SYSTEM: (_V.BOOK_TITLE, _V.CHARACTER_NAME, _V.PROFILE, _V.STORY),
    PromptKeys.CHAT_STORY: (_V.BOOK_TITLE, _V.CHARACTER_NAME, _V.STORY_SUMMARY),
    PromptKeys.CHAT_PASSAGES: (_V.BOOK_TITLE, _V.CHARACTER_NAME, _V.PLOT_SUMMARY, _V.PASSAGES),
    PromptKeys.SEARCH_QUERY: (_V.BOOK_TITLE, _V.CHARACTER_NAME),
    PromptKeys.RERANK: (_V.BOOK_TITLE, _V.CHARACTER_NAME, _V.PASSAGE_ID),
    PromptKeys.SEARCH_TOOL: (_V.BOOK_TITLE, _V.CHARACTER_NAME),
    PromptKeys.TOOL_STORY: (_V.BOOK_TITLE, _V.CHARACTER_NAME, _V.PLOT_SUMMARY),
    PromptKeys.CHAT_OPENING: (_V.CHARACTER_NAME, _V.OPENING),
    PromptKeys.CONNECTION_TEST: (),
    PromptKeys.TEACHER_SUMMARY: (_V.LANGUAGE, _V.STUDENT_NAME, _V.BOOK_TITLE, _V.CHARACTER_NAME),
    PromptKeys.BOOK_TRANSLATION: (_V.LANGUAGE, _V.BOOK_TITLE),
    PromptKeys.BOOK_SCENERY: (_V.BOOK_TITLE,),
    PromptKeys.BOOK_FIRST_WORDS: (_V.BOOK_TITLE,),
}

ALL_PROMPT_KEYS: tuple[str, ...] = tuple(_VARIABLES)


def variables_of(key: str) -> tuple[str, ...]:
    """The variables a prompt may use. A key the code does not know is a bug of the code: ValueError."""
    if key not in _VARIABLES:
        raise ValueError(f"'{key}' is not a known prompt key.")
    return _VARIABLES[key]


class PromptFileError(Exception):
    """The prompts file cannot be used. The message names the file and the key and says what is wrong; it never holds the text of
    a prompt, a book or a chat message, so it can be logged and shown."""

    def __init__(self, file_name: str, key: str | None, problem: str) -> None:
        super().__init__(f"{file_name}: {problem}" if key is None else f"{file_name}, prompt '{key}': {problem}")
        self.file_name = file_name
        self.key = key
        self.problem = problem


class PromptProvider(Protocol):
    """Where the prompts sent to the AI come from. No prompt is written in the code: they live in a file the user can read and
    edit, read again at every call, so a change is used without restarting the application."""

    def render(self, key: str, variables: Mapping[str, str]) -> str:
        """The prompt for a key with its variables replaced. Raises PromptFileError when the prompt is missing, empty, uses an
        unknown variable or the file is invalid: never a silent fallback to a default text. Raises ValueError (unknown key) or
        KeyError (a value the prompt needs is not given) when the code itself is wrong."""
        ...
