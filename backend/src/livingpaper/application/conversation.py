"""The limits of a conversation with a character, and its check (ConversationLimits and ConversationValidator in .NET). The browser
sends the whole conversation with each message (nothing is stored on the server), so the server checks it every time: it is input
from the network like any other."""

from collections.abc import Sequence
from enum import StrEnum

from livingpaper.application.chat_models import ChatMessage
from livingpaper.domain.limits import text_length


class ConversationLimits:
    # The most messages in a conversation, the user's and the character's together.
    MAX_MESSAGES = 100
    # Only the last ones go to the model: an old part of a long conversation matters less than the time and the cost of sending it
    # again and again.
    MAX_SENT_MESSAGES = 20
    MAX_MESSAGE_LENGTH = 4000


class ConversationProblem(StrEnum):
    """Why a conversation is refused. Only for the answer (HTTP 400), the log and the tests: never shown as is."""

    NO_MESSAGE = "NoMessage"
    TOO_MANY_MESSAGES = "TooManyMessages"
    UNKNOWN_ROLE = "UnknownRole"
    EMPTY_OR_TOO_LONG_MESSAGE = "EmptyOrTooLongMessage"
    LAST_MESSAGE_NOT_FROM_THE_USER = "LastMessageNotFromTheUser"


def check_conversation(messages: Sequence[ChatMessage] | None) -> ConversationProblem | None:
    """None when the conversation can be answered. The roles are those of the people in the conversation, never "system": a
    visitor must not be able to give the model instructions of its own authority. Lengths are counted as .NET counts them."""
    if not messages:
        return ConversationProblem.NO_MESSAGE
    if len(messages) > ConversationLimits.MAX_MESSAGES:
        return ConversationProblem.TOO_MANY_MESSAGES
    if any(message.role not in ("user", "assistant") for message in messages):
        return ConversationProblem.UNKNOWN_ROLE
    if any(
        not message.content.strip() or text_length(message.content) > ConversationLimits.MAX_MESSAGE_LENGTH
        for message in messages
    ):
        return ConversationProblem.EMPTY_OR_TOO_LONG_MESSAGE
    return None if messages[-1].role == "user" else ConversationProblem.LAST_MESSAGE_NOT_FROM_THE_USER
