"""The chat with a character. The page needs JavaScript: in personal mode the conversation lives in the page and disappears
when it is left (nothing is stored on the server); in platform mode a visitor conversation is stored and can be reopened.
Each message is sent by fetch (POST ?handler=Message) with the whole conversation; the reply comes back as NDJSON, one JSON
object per line, so it can be shown while it is written:
  {"type":"conversation","id":"..."}  the stored conversation, in platform mode, before the reply
  {"type":"notice","code":"..."} the passages of the book could not be used as intended, before the reply
  {"type":"text","text":"..."}   a piece of the reply
  {"type":"error","code":"..."}  the reply stopped (a ChatFailure); the page says why in its own words
  {"type":"done"}                the reply is complete
The text of the messages is never logged: only counts and codes."""

import json
import logging
import secrets
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import Response, StreamingResponse

from livingpaper.application.character_chat import CharacterChat, ChatFailure, ChatReplyError, is_conversation_id
from livingpaper.application.chat_models import ChatMessage
from livingpaper.application.conversation import ConversationLimits, check_conversation
from livingpaper.application.conversations import ConversationService
from livingpaper.application.passages import BookShelf
from livingpaper.domain.book import Book, Character
from livingpaper.web.localization.localizer import Localizer
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.character import find_character
from livingpaper.web.pages.common import is_handler, model_choices_of
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import is_visitor, visitor_chat_available
from livingpaper.web.visitor_id import visitor_id

router = APIRouter()
logger = logging.getLogger(__name__)

# 100 messages of 4,000 characters, each up to 4 bytes in UTF-8, and the JSON around them.
MAX_BODY_BYTES = 2_000_000


@router.get("/books/{book_id}/characters/{position:int}/chat")
def chat_page(request: Request, book_id: str, position: int, conversation: str | None = None) -> Response:
    found, character = find_character(request, book_id, position)
    t = localizer_of(request)
    available = visitor_chat_available(request) if is_visitor(request) else model_choices_of(request).chat_available()
    stored = _opened(request, found.book, character, conversation)
    history = [{"role": message.role, "content": message.content} for message in stored.messages] if stored else []
    context = {
        "book": found.book,
        "character": character,
        "chat_available": available,
        # Without JavaScript there is no chat: the page then reads as any other (see "is-chat" in components.css).
        "body_class": "is-chat" if available else None,
        "max_length": ConversationLimits.MAX_MESSAGE_LENGTH,
        "script_texts": json.dumps(_script_texts(t, character), ensure_ascii=False).replace("<", "\\u003c"),
        "kept": is_visitor(request),
        "conversation_id": stored.id if stored else "",
        "history": json.dumps(history, ensure_ascii=False).replace("<", "\\u003c"),
        "history_messages": history,
    }
    return templates_of(request).response(request, "chat.html", context)


@router.post("/books/{book_id}/characters/{position:int}/chat")
async def chat_message(request: Request, book_id: str, position: int, handler: str | None = None) -> Response:
    if not is_handler(handler, "Message"):
        raise HTTPException(status_code=400)
    found, character = find_character(request, book_id, position)
    body = await _read_body(request)
    conversation, conversation_id = _conversation(body)
    problem = check_conversation(conversation) if conversation is not None else "UnknownRole"
    if problem is not None or conversation is None:
        logger.info("A conversation was refused: %s.", problem)
        return Response(status_code=400)
    available = visitor_chat_available(request) if is_visitor(request) else model_choices_of(request).chat_available()
    if not available:
        return Response(status_code=409)
    stored_id: str | None = None
    if is_visitor(request):
        owner = visitor_id(request)
        stored_id = conversation_id if conversation_id is not None else secrets.token_hex(16)
        history = conversations_of(request).history_or_client(stored_id, owner, conversation)
        if history is None:
            raise HTTPException(status_code=404)
        owned = conversations_of(request).owned(stored_id, owner)
        if owned is not None and (owned.book_id != str(found.book.id) or owned.character_position != character.position):
            raise HTTPException(status_code=404)
        conversation = history
        problem = check_conversation(conversation)
        if problem is not None:
            logger.info("A conversation was refused: %s.", problem)
            return Response(status_code=400)
        saved = conversations_of(request).record_user_message(
            conversation_id=stored_id,
            owner_id=owner,
            book_id=str(found.book.id),
            character_position=character.position,
            character_name=character.name,
            book_title=found.book.title,
            user_message=conversation[-1].content,
        )
        if saved is None:
            raise HTTPException(status_code=404)
    shelf = BookShelf.EXAMPLES if found.is_example else BookShelf.LIBRARY
    events = _events(
        request,
        character_chat_of(request),
        found.book,
        character,
        conversation,
        shelf,
        conversation_id if stored_id is None else stored_id,
        stored_id,
    )
    # A proxy in front must not hold the reply back.
    headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    return StreamingResponse(events, media_type="application/x-ndjson; charset=utf-8", headers=headers)


def character_chat_of(request: Request) -> CharacterChat:
    make: Any = request.app.state.make_character_chat
    chat: CharacterChat = make(is_visitor(request))
    return chat


def conversations_of(request: Request) -> ConversationService:
    service: ConversationService = request.app.state.conversations
    return service


def _opened(request: Request, book: Book, character: Character, conversation_id: str | None) -> Any:
    if not is_visitor(request) or not conversation_id:
        return None
    if not is_conversation_id(conversation_id):
        raise HTTPException(status_code=404)
    found = conversations_of(request).owned(conversation_id, visitor_id(request))
    if found is None or found.book_id != str(book.id) or found.character_position != character.position:
        raise HTTPException(status_code=404)
    return found


async def _events(
    request: Request,
    chat: CharacterChat,
    book: Book,
    character: Character,
    conversation: list[ChatMessage],
    shelf: BookShelf,
    conversation_id: str | None,
    stored_id: str | None,
) -> AsyncIterator[str]:
    reply = ""
    try:
        if stored_id is not None:
            yield _line({"type": "conversation", "id": stored_id})
        async for event in chat.reply(book, character, conversation, shelf, conversation_id):
            if event.kind == "notice":
                yield _line({"type": "notice", "code": event.value})
            else:
                reply += event.value
                yield _line({"type": "text", "text": event.value})
        yield _line({"type": "done"})
    except ChatReplyError as error:
        logger.warning("A reply of a character could not be written: %s.", error.failure)
        yield _line({"type": "error", "code": str(error.failure)})
    except Exception as error:
        logger.error("A reply of a character stopped: %s.", type(error).__name__)
        yield _line({"type": "error", "code": str(ChatFailure.UNEXPECTED)})
    finally:
        # The visitor message is already stored; keep a partial reply too, including when the client disconnects.
        if stored_id is not None:
            conversations_of(request).record_reply(stored_id, visitor_id(request), reply)


def _line(value: dict[str, str]) -> str:
    return json.dumps(value, ensure_ascii=False) + "\n"


async def _read_body(request: Request) -> bytes:
    """The body, refused beyond the limit before it is all read."""
    length = request.headers.get("content-length")
    if length is not None and (not length.isdigit() or int(length) > MAX_BODY_BYTES):
        raise HTTPException(status_code=413)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise HTTPException(status_code=413)
        chunks.append(chunk)
    return b"".join(chunks)


def _conversation(body: bytes) -> tuple[list[ChatMessage] | None, str | None]:
    """{"messages": [{"role": "user", "content": "..."}], "conversationId": "..."}: the messages, None when it is not that, and the
    id of the conversation, which only groups the traces (None when it is not a valid one, see is_conversation_id)."""
    try:
        incoming = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400) from None
    messages = incoming.get("messages") if isinstance(incoming, dict) else None
    conversation_id = incoming.get("conversationId") if isinstance(incoming, dict) else None
    if not is_conversation_id(conversation_id):
        conversation_id = None
    if not isinstance(messages, list):
        return None, None
    conversation: list[ChatMessage] = []
    for message in messages:
        role = message.get("role") if isinstance(message, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if role not in ("user", "assistant") or not isinstance(content, str):
            return None, None
        conversation.append(ChatMessage(role, content))
    return conversation, conversation_id


def _script_texts(t: Localizer, character: Character) -> dict[str, Any]:
    """The texts the script shows, as JSON in the page: it has no translation file of its own."""
    name = character.name
    # Each key is written where it is used, so the test that looks for the keys in use finds it.
    errors = {
        "noModel": t("chat.failure.noModel"),
        "modelUnreachable": t("chat.failure.modelUnreachable"),
        "replyCut": t("chat.failure.replyCut"),
        "modelRefused": t("chat.failure.modelRefused"),
        "contentFiltered": t("chat.failure.contentFiltered"),
        "invalidReply": t("chat.failure.invalidReply"),
        "replyTooLong": t("chat.failure.replyTooLong"),
        "promptFile": t("chat.failure.promptFile"),
        "unexpected": t("chat.failure.unexpected"),
    }
    errors |= {"refused": t("chat.error.refused"), "notFound": t("chat.error.notFound"), "network": t("chat.error.network")}
    return {
        "you": t("chat.you"),
        "writing": t("chat.writing", name=name),
        "interrupted": t("chat.interrupted"),
        "jump": t("chat.jump"),
        "name": name,
        "maxMessages": ConversationLimits.MAX_MESSAGES,
        "limitTitle": t("chat.limit.title"),
        "limit": t("chat.limit", max=ConversationLimits.MAX_MESSAGES),
        "errorTitle": t("chat.error.title"),
        "notices": {"rewriteFailed": t("chat.notice.rewriteFailed"), "searchFailed": t("chat.notice.searchFailed")},
        "errors": errors,
    }
