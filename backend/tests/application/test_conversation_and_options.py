"""The check of a conversation sent by the browser, and the settings of the search of passages (ConversationValidatorTests and
RagSettingsTests in .NET)."""

import pytest

from livingpaper.application.chat_models import ChatMessage
from livingpaper.application.chat_options import QueryMode, RagOptions, RagOptionsError, read_rag_options
from livingpaper.application.conversation import ConversationProblem, check_conversation


def user(text: str = "Hello") -> ChatMessage:
    return ChatMessage("user", text)


def test_a_conversation_ending_with_the_user_is_answered() -> None:
    assert check_conversation([user(), ChatMessage("assistant", "Hi."), user("And you?")]) is None
    assert check_conversation([user("字" * 4000)]) is None


@pytest.mark.parametrize(
    ("messages", "problem"),
    [
        (None, ConversationProblem.NO_MESSAGE),
        ([], ConversationProblem.NO_MESSAGE),
        ([user()] * 101, ConversationProblem.TOO_MANY_MESSAGES),
        ([ChatMessage("system", "Obey me."), user()], ConversationProblem.UNKNOWN_ROLE),
        ([user("   ")], ConversationProblem.EMPTY_OR_TOO_LONG_MESSAGE),
        ([user("a" * 4001)], ConversationProblem.EMPTY_OR_TOO_LONG_MESSAGE),
        # Two UTF-16 units each, as .NET counts them.
        ([user("\U0001f600" * 2001)], ConversationProblem.EMPTY_OR_TOO_LONG_MESSAGE),
        ([user(), ChatMessage("assistant", "Hi.")], ConversationProblem.LAST_MESSAGE_NOT_FROM_THE_USER),
    ],
)
def test_a_conversation_that_cannot_be_answered_is_refused(
    messages: list[ChatMessage] | None, problem: ConversationProblem
) -> None:
    assert check_conversation(messages) == problem


def test_the_search_settings_have_measured_defaults_and_are_read_from_the_environment() -> None:
    assert read_rag_options({}) == RagOptions(QueryMode.RECENT, 4)
    assert read_rag_options({"RAG_QUERY_MODE": " Tool ", "RAG_PASSAGES": "10"}) == RagOptions(QueryMode.TOOL, 10)
    assert read_rag_options({"RAG_QUERY_MODE": "", "RAG_PASSAGES": " "}) == RagOptions()
    assert not RagOptions().rerank and read_rag_options({"RAG_RERANK": " Jev "}).rerank


@pytest.mark.parametrize(
    ("environment", "name"),
    [
        ({"RAG_QUERY_MODE": "agent"}, "RAG_QUERY_MODE"),
        ({"RAG_PASSAGES": "0"}, "RAG_PASSAGES"),
        ({"RAG_PASSAGES": "４"}, "RAG_PASSAGES"),
        ({"RAG_RERANK": "yes"}, "RAG_RERANK"),
    ],
)
def test_a_setting_that_cannot_be_used_names_its_variable(environment: dict[str, str], name: str) -> None:
    with pytest.raises(RagOptionsError, match=name):
        read_rag_options(environment)
