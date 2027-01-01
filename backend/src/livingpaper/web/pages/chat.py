"""The chat with a character. The page needs JavaScript: in personal mode the conversation lives in the page and disappears
when it is left (nothing is stored on the server); in platform mode a visitor conversation is stored and can be reopened.
Each message is sent by fetch (POST ?handler=Message) with the whole conversation; the reply comes back as NDJSON, one JSON
object per line, so it can be shown while it is written:
  {"type":"conversation","id":"..."}  the stored conversation, in platform mode, before the reply
  {"type":"notice","code":"..."} the passages of the book could not be used as intended, before the reply
  {"type":"text","text":"..."}   a piece of the reply
  {"type":"error","code":"..."}  the reply stopped (a ChatFailure); the page says why in its own words
  {"type":"calm"}                the text is a word of the site (a limit, a budget), not a reply: the message was not taken
  {"type":"blocked"}             the conversation is closed by the kill switch
  {"type":"done"}                the reply is complete
The text of the messages is never logged: only counts and codes."""

import asyncio
import json
import logging
import secrets
from collections.abc import AsyncGenerator, AsyncIterator
from datetime import datetime
from decimal import Decimal
from typing import Any

from anyio import CancelScope
from fastapi import APIRouter, HTTPException, Request
from starlette.background import BackgroundTask
from starlette.responses import Response, StreamingResponse
from starlette.types import Send

from livingpaper.application.alerts import AlertService
from livingpaper.application.books import BookLookup
from livingpaper.application.budgets import BudgetService
from livingpaper.application.character_chat import CharacterChat, ChatFailure, ChatReplyError, is_conversation_id
from livingpaper.application.chat_models import ChatBill, ChatMessage, UsageMeter
from livingpaper.application.classes import Classroom
from livingpaper.application.conversation import ConversationLimits, check_conversation
from livingpaper.application.conversations import ConversationService
from livingpaper.application.moderation import Judgement, openai_moderation_key
from livingpaper.application.passages import BookShelf
from livingpaper.application.settings import SettingsFileError
from livingpaper.domain.book import Book, Character
from livingpaper.domain.costs import CostLine, call_cost, paris_day, tokens_from_letters
from livingpaper.domain.providers import LlmSettings
from livingpaper.web.drawings import drawn
from livingpaper.web.localization.localizer import Localizer
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.character import find_character
from livingpaper.web.pages.common import is_handler, model_choices_of
from livingpaper.web.student_session import STUDENT_COOKIE
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import class_chat_state, guest_chat_available, is_student, is_visitor, trial_class
from livingpaper.web.visitor_id import visitor_id

router = APIRouter()
logger = logging.getLogger(__name__)

# 100 messages of 4,000 characters, each up to 4 bytes in UTF-8, and the JSON around them.
MAX_BODY_BYTES = 2_000_000


@router.get("/books/{book_id}/characters/{position:int}/chat")
def chat_page(request: Request, book_id: str, position: int, conversation: str | None = None) -> Response:
    found, character = find_character(request, book_id, position)
    t = localizer_of(request)
    texts = _script_texts(t, drawn(found.book, character, t.language).name)
    student = is_student(request)
    visitor = is_visitor(request)
    trial = trial_class(request)
    guest = student or visitor
    available = guest_chat_available(request, found.book.id) if guest else model_choices_of(request).chat_available()
    stored = _opened(request, found.book, character, conversation)
    history = [{"role": message.role, "content": message.content} for message in stored.messages] if stored else []
    context = {
        "book": found.book,
        "character": character,
        "chat_available": available,
        # Without JavaScript there is no chat: the page then reads as any other (see "is-chat" in chat.css).
        "body_class": "is-chat" if available else None,
        "max_length": ConversationLimits.MAX_MESSAGE_LENGTH,
        "script_texts": json.dumps(texts, ensure_ascii=False).replace("<", "\\u003c"),
        "kept": guest and trial is None,
        "conversation_id": stored.id if stored else "",
        "history": json.dumps(history, ensure_ascii=False).replace("<", "\\u003c"),
        "history_messages": history,
        "turnstile_site_key": _turnstile_site_key(request) if visitor and trial is None else "",
        "blocked": bool(stored.blocked) if stored else False,
        "blocked_text": t("chat.blocked") if stored and stored.blocked else "",
    }
    return templates_of(request).response(request, "chat.html", context)


@router.post("/books/{book_id}/characters/{position:int}/chat")
async def chat_message(request: Request, book_id: str, position: int, handler: str | None = None) -> Response:
    if not is_handler(handler, "Message"):
        raise HTTPException(status_code=400)
    found, character = find_character(request, book_id, position)
    body = await _read_body(request)
    conversation, conversation_id, turnstile_token = _conversation(body)
    student = is_student(request)
    visitor = is_visitor(request)
    if student:
        if conversation is None or not conversation or conversation[-1].role != "user":
            logger.info("A conversation was refused: %s.", "UnknownRole")
            return Response(status_code=400)
    else:
        problem = check_conversation(conversation) if conversation is not None else "UnknownRole"
        if problem is not None or conversation is None:
            logger.info("A conversation was refused: %s.", problem)
            return Response(status_code=400)
    # A teacher trying a book for one of their classes: the rules, the model and the budget of the class, and nothing is kept.
    trial = trial_class(request)
    if trial is not None:
        return await _trial_message(request, found, character, conversation, conversation_id, trial)
    if student:
        available = True
    elif visitor:
        available = guest_chat_available(request, found.book.id)
    else:
        available = model_choices_of(request).chat_available()
    if not available:
        return Response(status_code=409)
    stored_chat = visitor or student
    if student:
        refused = _student_gate(request)
        if refused is not None:
            return refused
    elif visitor:
        refused = await _visitor_gate(request, conversation, turnstile_token)
        if refused is not None:
            return refused
    try:
        stored_id: str | None = None
        if stored_chat:
            owner = _chat_owner(request)
            if student:
                stored_id, conversation, refused_student = _student_history(request, conversation, conversation_id, owner)
                if refused_student is not None:
                    _release_reply(request)
                    return refused_student
            else:
                stored_id = conversation_id if conversation_id is not None else secrets.token_hex(16)
                history = conversations_of(request).history_or_client(stored_id, owner, conversation)
                if history is None:
                    raise HTTPException(status_code=404)
                conversation = history
            owned = conversations_of(request).owned(stored_id, owner)
            if owned is not None and (owned.book_id != str(found.book.id) or owned.character_position != character.position):
                raise HTTPException(status_code=404)
            if owned is not None and owned.blocked:
                return _blocked_reply(request, stored_id, closed=True)
            problem = check_conversation(conversation)
            if problem is not None:
                logger.info("A conversation was refused: %s.", problem)
                _release_reply(request)
                return Response(status_code=400)
            judgement, judged = await _judge_visitor(request, conversation, from_store=owned is not None)
            student_row = getattr(request.state, "student", None)
            saved = conversations_of(request).record_user_message(
                conversation_id=stored_id,
                owner_id=owner,
                book_id=str(found.book.id),
                character_position=character.position,
                character_name=character.name,
                book_title=found.book.title,
                user_message=conversation[-1].content,
                student_id=None if student_row is None else student_row.id,
                class_id=None if student_row is None else student_row.class_id,
            )
            if saved is None:
                raise HTTPException(status_code=404)
            if student_row is not None:
                request.app.state.students.note_message(student_row.id)
            if judgement.blocked:
                conversations_of(request).mark_blocked(stored_id, owner)
                alerts_of(request).record(
                    stored_id,
                    judged,
                    judgement.categories,
                    secrets.token_hex(16),
                    class_id=None if student_row is None else student_row.class_id,
                )
                blocked = _blocked_reply(request, stored_id, closed=False)
                blocked.background = BackgroundTask(_mail_alert, request)
                return blocked
        shelf = BookShelf.EXAMPLES if found.is_example else BookShelf.LIBRARY
        bill = ChatBill() if stored_chat else None
        events = _events(
            request,
            character_chat_of(request),
            found.book,
            character,
            conversation,
            shelf,
            conversation_id if stored_id is None else stored_id,
            stored_id,
            bill,
        )
        # A proxy in front must not hold the reply back.
        headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        if stored_chat:
            streamed = _ClosingStream(
                events,
                media_type="application/x-ndjson; charset=utf-8",
                headers=headers,
                request=request,
            )
            return streamed
        return StreamingResponse(events, media_type="application/x-ndjson; charset=utf-8", headers=headers)
    except Exception:
        if stored_chat:
            _release_reply(request)
        raise


async def _trial_message(
    request: Request,
    found: BookLookup,
    character: Character,
    conversation: list[ChatMessage],
    conversation_id: str | None,
    trial: Classroom,
) -> Response:
    """The page holds the whole conversation, as in personal mode. A message stopped by the moderation is not answered and leaves
    no alert: an alert is about a student."""
    refused = _class_gate(request, trial.id, f"teacher:{trial.teacher_id}")
    if refused is not None:
        return refused
    try:
        judgement, _ = await _judge_visitor(request, conversation, from_store=False)
        conversation_id = conversation_id or secrets.token_hex(16)
        if judgement.blocked:
            return _blocked_reply(request, conversation_id, closed=False)
        shelf = BookShelf.EXAMPLES if found.is_example else BookShelf.LIBRARY
        chat = character_chat_of(request)
        events = _events(request, chat, found.book, character, conversation, shelf, conversation_id, None, ChatBill())
        headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
        return _ClosingStream(events, media_type="application/x-ndjson; charset=utf-8", headers=headers, request=request)
    except Exception:
        _release_reply(request)
        raise


class _ClosingStream(StreamingResponse):
    """Closes the reply when the visitor leaves, so the cost is stored and the in-flight slot is released."""

    def __init__(
        self,
        content: AsyncIterator[str],
        media_type: str,
        headers: dict[str, str],
        request: Request | None = None,
    ) -> None:
        super().__init__(content, media_type=media_type, headers=headers)
        self._request = request

    async def stream_response(self, send: Send) -> None:
        try:
            await super().stream_response(send)
        finally:
            try:
                close = getattr(self.body_iterator, "aclose", None)
                if close is not None:
                    # Starlette cancels this task when the visitor leaves, and every wait after that: the closing is not.
                    with CancelScope(shield=True):
                        await close()
            finally:
                # aclose on a generator that never started does not run its finally, so the slot is released here too.
                if self._request is not None:
                    _release_reply(self._request)


def character_chat_of(request: Request) -> CharacterChat:
    make: Any = request.app.state.make_character_chat
    chat: CharacterChat = make(is_visitor(request), is_student(request) or trial_class(request) is not None)
    return chat


def conversations_of(request: Request) -> ConversationService:
    service: ConversationService = request.app.state.conversations
    return service


def alerts_of(request: Request) -> AlertService:
    service: AlertService = request.app.state.alerts
    return service


def _mail_alert(request: Request) -> None:
    """The alert e-mail holds no message text. A mail failure never stops the chat, nor the e-mail to the other person."""
    for warn in (_warn_admin, _warn_teacher):
        try:
            warn(request)
        except Exception:
            logger.warning("An alert e-mail could not be sent.")


def _warn_admin(request: Request) -> None:
    admin = request.app.state.admin_store.get()
    if admin is not None:
        request.app.state.mail.send_kill_switch_alert(to=admin.email, language="en", recipient="admin")


def _warn_teacher(request: Request) -> None:
    student = getattr(request.state, "student", None)
    if student is None:
        return
    classroom = request.app.state.classes.store.get(student.class_id)
    teacher = None if classroom is None else request.app.state.teachers.get_account(classroom.teacher_id)
    if teacher is not None:
        request.app.state.mail.send_kill_switch_alert(to=teacher.email, language=teacher.language, recipient="teacher")


def openai_moderation_key_of(app: object) -> str | None:
    try:
        settings = app.state.llm_settings.repository.load()  # type: ignore[attr-defined]
    except SettingsFileError:
        return None
    return openai_moderation_key(settings)


def _opened(request: Request, book: Book, character: Character, conversation_id: str | None) -> Any:
    if not (is_visitor(request) or is_student(request)) or not conversation_id:
        return None
    if not is_conversation_id(conversation_id):
        raise HTTPException(status_code=404)
    found = conversations_of(request).owned(conversation_id, _chat_owner(request))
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
    bill: ChatBill | None = None,
) -> AsyncIterator[str]:
    reply_text = ""
    opening = drawn(book, character, localizer_of(request).language).opening
    reply = _in_its_own_task(chat.reply(book, character, conversation, shelf, conversation_id, bill, opening))
    try:
        if stored_id is not None:
            yield _line({"type": "conversation", "id": stored_id})
        async for event in reply:
            if event.kind == "notice":
                yield _line({"type": "notice", "code": event.value})
            else:
                reply_text += event.value
                yield _line({"type": "text", "text": event.value})
        yield _line({"type": "done"})
    except ChatReplyError as error:
        logger.warning("A reply of a character could not be written: %s.", error.failure)
        yield _line({"type": "error", "code": str(error.failure)})
    except Exception as error:
        logger.error("A reply of a character stopped: %s.", type(error).__name__)
        yield _line({"type": "error", "code": str(ChatFailure.UNEXPECTED)})
    finally:
        try:
            with CancelScope(shield=True):
                await reply.aclose()
        except Exception:
            logger.error("A reply of a character could not be closed.")
        try:
            # The visitor message is already stored; keep a partial reply too, including when the client disconnects.
            if stored_id is not None:
                conversations_of(request).record_reply(stored_id, _chat_owner(request), reply_text)
        finally:
            if bill is not None:
                try:
                    _store_bill(request, bill, conversation)
                finally:
                    _release_reply(request)


async def _in_its_own_task[T](items: AsyncIterator[T]) -> AsyncGenerator[T]:
    """The same items, made in a task of their own. When the visitor leaves, that task is stopped and waited for: the calls to the
    models have then counted their tokens, and the cost of a cut reply can be stored."""
    ready: asyncio.Queue[T | None] = asyncio.Queue()

    async def make() -> None:
        try:
            async for item in items:
                ready.put_nowait(item)
        finally:
            ready.put_nowait(None)

    task = asyncio.create_task(make())
    try:
        while (item := await ready.get()) is not None:
            yield item
        await task
    finally:
        task.cancel()
        with CancelScope(shield=True):
            await asyncio.wait({task})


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


def _conversation(body: bytes) -> tuple[list[ChatMessage] | None, str | None, str]:
    """{"messages": [{"role": "user", "content": "..."}], "conversationId": "..."}: the messages, None when it is not that, and the
    id of the conversation, which only groups the traces (None when it is not a valid one, see is_conversation_id)."""
    try:
        incoming = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=400) from None
    messages = incoming.get("messages") if isinstance(incoming, dict) else None
    conversation_id = incoming.get("conversationId") if isinstance(incoming, dict) else None
    token = incoming.get("turnstileToken") if isinstance(incoming, dict) else None
    turnstile_token = token if isinstance(token, str) else ""
    if not is_conversation_id(conversation_id):
        conversation_id = None
    if not isinstance(messages, list):
        return None, None, turnstile_token
    conversation: list[ChatMessage] = []
    for message in messages:
        role = message.get("role") if isinstance(message, dict) else None
        content = message.get("content") if isinstance(message, dict) else None
        if role not in ("user", "assistant") or not isinstance(content, str):
            return None, None, turnstile_token
        conversation.append(ChatMessage(role, content))
    return conversation, conversation_id, turnstile_token


def _script_texts(t: Localizer, name: str) -> dict[str, Any]:
    """The texts the script shows, as JSON in the page: it has no translation file of its own."""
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
        "isWriting": t("chat.status.writing"),
        "listens": t("chat.status.listening"),
        "closed": t("chat.status.closed"),
        "interrupted": t("chat.interrupted"),
        "jump": t("chat.jump"),
        "name": name,
        "maxMessages": ConversationLimits.MAX_MESSAGES,
        "limitTitle": t("chat.limit.title"),
        "limit": t("chat.limit", max=ConversationLimits.MAX_MESSAGES),
        "errorTitle": t("chat.error.title"),
        "calmTitle": t("chat.calm.title"),
        "notices": {"rewriteFailed": t("chat.notice.rewriteFailed"), "searchFailed": t("chat.notice.searchFailed")},
        "errors": errors,
        "turnstile": t("chat.turnstile"),
    }


def _turnstile_site_key(request: Request) -> str:
    site = getattr(request.app.state.settings, "turnstile_site_key", None) or ""
    secret = getattr(request.app.state.settings, "turnstile_secret_key", None) or ""
    return site if site and secret else ""


async def _judge_visitor(request: Request, conversation: list[ChatMessage], from_store: bool) -> tuple[Judgement, str]:
    """Judge the new message. A stored history was already judged; a client history is judged in one call."""
    moderator = request.app.state.moderator
    texts = [conversation[-1].content] if from_store else [message.content for message in conversation if message.role == "user"]
    judged = await moderator.judge_many(texts)
    newest = conversation[-1].content
    if len(judged) == len(texts):
        for text, item in zip(texts, judged, strict=True):
            if item.blocked:
                return item, text
    if len(judged) != len(texts) or any(item.failed for item in judged):
        logger.warning("A moderation call failed; the message is answered.")
        return Judgement(blocked=False, categories=(), failed=True), newest
    return Judgement(blocked=False, categories=(), failed=False), newest


def _blocked_reply(request: Request, conversation_id: str, closed: bool) -> StreamingResponse:
    t = localizer_of(request)
    text = t("chat.blockedClosed") if closed else t("chat.blocked")

    async def events() -> AsyncIterator[str]:
        yield _line({"type": "conversation", "id": conversation_id})
        yield _line({"type": "text", "text": text})
        yield _line({"type": "blocked"})
        yield _line({"type": "done"})

    headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    return _ClosingStream(events(), media_type="application/x-ndjson; charset=utf-8", headers=headers, request=request)


def _calm(text: str) -> StreamingResponse:
    async def events() -> AsyncIterator[str]:
        yield _line({"type": "calm"})
        yield _line({"type": "text", "text": text})
        yield _line({"type": "done"})

    headers = {"Cache-Control": "no-store", "X-Accel-Buffering": "no"}
    return StreamingResponse(events(), media_type="application/x-ndjson; charset=utf-8", headers=headers)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"


async def _visitor_gate(request: Request, conversation: list[ChatMessage], turnstile_token: str) -> Response | None:
    """Turnstile, the rate limit and the budgets, before a visitor message starts. A calm NDJSON reply, never an error page."""
    t = localizer_of(request)
    budgets = request.app.state.budgets
    budgets.clock = request.app.state.clock
    vid = visitor_id(request)
    ip_hash = request.app.state.ip_hasher.hash_ip(_client_ip(request))
    budgets.forget_old_ips()
    turnstile = getattr(request.app.state, "turnstile", None)
    if (
        turnstile is not None
        and budgets.first_message(vid)
        and (not turnstile_token.strip() or not await turnstile.verify(turnstile_token, _client_ip(request)))
    ):
        return _calm(t("chat.turnstile"))
    if not budgets.allow_message(ip_hash):
        return _calm(t("chat.rateLimit"))
    spent = budgets.may_start(vid, ip_hash)
    if spent is not None:
        return _calm(t("chat.resting"))
    if not budgets.begin_reply(vid, ip_hash):
        return _calm(t("chat.busy"))
    try:
        budgets.record_message(ip_hash)
        budgets.remember_visitor(vid)
    except Exception:
        budgets.end_reply(vid, ip_hash)
        raise
    request.state.reply_in_flight = (vid, ip_hash)
    _ = conversation
    return None


def _release_reply(request: Request) -> None:
    student_flight = getattr(request.state, "student_reply", None)
    if student_flight is not None:
        request.state.student_reply = None
        request.app.state.students.end_reply(student_flight)
        return
    flight = getattr(request.state, "reply_in_flight", None)
    if flight is None:
        return
    request.state.reply_in_flight = None
    request.app.state.budgets.end_reply(flight[0], flight[1])


def _store_bill(request: Request, bill: ChatBill, conversation: list[ChatMessage]) -> None:
    if bill.reply.input_tokens == 0 and bill.reply.output_tokens == 0:
        letters = sum(len(message.content) for message in conversation)
        bill.reply.add(tokens_from_letters(letters), 0, tokens_from_letters(1))
    budgets = request.app.state.budgets
    budgets.clock = request.app.state.clock
    student = getattr(request.state, "student", None)
    trial = trial_class(request)
    class_id = trial.id if trial is not None else None if student is None else student.class_id
    vid = "" if class_id is not None else visitor_id(request)
    ip_hash = "" if class_id is not None else request.app.state.ip_hasher.hash_ip(_client_ip(request))
    now = request.app.state.clock.now()
    day = paris_day(now)
    try:
        settings = request.app.state.llm_settings.repository.load()
    except SettingsFileError:
        return
    _store_usage(budgets, now, day, vid, ip_hash, "reply", bill.chat_model_id, bill.reply, settings, class_id)
    _store_usage(budgets, now, day, vid, ip_hash, "search", bill.chat_model_id, bill.search, settings, class_id)
    _store_usage(budgets, now, day, vid, ip_hash, "embedding", bill.embedding_model_id, bill.embedding, settings, class_id)
    if bill.rerank.input_tokens:
        # Its provider says what the call cost: the model is not one of the settings.
        budgets.add_line(
            CostLine(
                at=now,
                day=day,
                visitor_id=vid,
                ip_hash=ip_hash,
                kind="rerank",
                model_id=bill.rerank_model_id,
                input_tokens=bill.rerank.input_tokens,
                cached_input_tokens=0,
                output_tokens=0,
                cost=bill.rerank_cost,
                class_id=class_id,
            )
        )


def _store_usage(
    budgets: BudgetService,
    now: datetime,
    day: str,
    visitor: str,
    ip_hash: str,
    kind: str,
    model_id: str,
    usage: UsageMeter,
    settings: LlmSettings,
    class_id: str | None = None,
) -> None:
    if usage.input_tokens == 0 and usage.output_tokens == 0:
        return
    model = settings.find_model(model_id) if model_id else None
    input_price = None if model is None else model.input_price
    output_price = None if model is None else model.output_price
    if kind == "embedding":
        output_price = output_price if output_price is not None else input_price
    cost = call_cost(usage.input_tokens, usage.output_tokens, input_price, output_price, usage.cached_input_tokens)
    budgets.add_line(
        CostLine(
            at=now,
            day=day,
            visitor_id=visitor,
            ip_hash=ip_hash,
            kind=kind,
            model_id=model_id or "",
            input_tokens=usage.input_tokens,
            cached_input_tokens=usage.cached_input_tokens,
            output_tokens=usage.output_tokens,
            cost=Decimal(0) if cost is None else cost,
            class_id=class_id,
        )
    )


def _chat_owner(request: Request) -> str:
    student = getattr(request.state, "student", None)
    if student is not None:
        return str(student.id)
    return visitor_id(request)


def _student_history(
    request: Request, conversation: list[ChatMessage], conversation_id: str | None, owner: str
) -> tuple[str, list[ChatMessage], Response | None]:
    """The history of a student comes from the server. The browser only sends the new message."""
    if not conversation or conversation[-1].role != "user":
        return "", conversation, Response(status_code=400)
    newest = conversation[-1]
    if conversation_id and is_conversation_id(conversation_id):
        found = conversations_of(request).store.get(conversation_id)
        if found is not None and found.visitor_id != owner:
            raise HTTPException(status_code=404)
        if found is not None:
            stored = [ChatMessage(message.role, message.content) for message in found.messages]
            if stored and stored[-1].role == "user" and stored[-1].content == newest.content:
                return conversation_id, stored, None
            return conversation_id, [*stored, newest], None
    return secrets.token_hex(16), [newest], None


def _student_gate(request: Request) -> Response | None:
    student = request.state.student
    return _class_gate(request, student.class_id, student.id)


def _class_gate(request: Request, class_id: str, writer: str) -> Response | None:
    """The state of the class, the messages of the writer in the last hour, and one reply at a time. writer: a student, or a
    teacher who tries a book."""
    t = localizer_of(request)
    state = class_chat_state(request, class_id)
    if not state.on:
        if is_student(request) and state.reason in {"closed", "teacher_disabled"}:
            request.app.state.students.sign_out(request.cookies.get(STUDENT_COOKIE))
        return _calm(t(state.text_key) if state.text_key else t("classChat.closed"))
    students = request.app.state.students
    students.clock = request.app.state.clock
    limit = request.app.state.budgets.limits().messages_per_hour
    if not students.allow_message(writer, limit):
        return _calm(t("chat.rateLimit"))
    if not students.begin_reply(writer):
        return _calm(t("chat.busy"))
    try:
        students.record_message(writer)
    except Exception:
        students.end_reply(writer)
        raise
    request.state.student_reply = writer
    return None
