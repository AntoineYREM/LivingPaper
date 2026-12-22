"""Who is looking, in platform mode: a visitor sees only the books offered to the public."""

from fastapi import HTTPException, Request

from livingpaper.application.classes import ClassChatState, Classroom
from livingpaper.application.conversations import StoredConversation
from livingpaper.application.platform_offer import OfferService
from livingpaper.domain.book import BookId


def is_platform(request: Request) -> bool:
    return bool(request.app.state.settings.mode == "platform")


def is_admin(request: Request) -> bool:
    return bool(getattr(request.state, "admin_signed_in", False))


def is_teacher(request: Request) -> bool:
    return bool(getattr(request.state, "teacher_signed_in", False))


def is_student(request: Request) -> bool:
    return getattr(request.state, "student", None) is not None


def is_visitor(request: Request) -> bool:
    return is_platform(request) and not is_admin(request) and not is_student(request)


def reads_as_guest(request: Request) -> bool:
    """A visitor or a student: no export, no edit of a book, no settings."""
    return is_visitor(request) or is_student(request)


def offer_of(request: Request) -> OfferService:
    offer: OfferService = request.app.state.platform_offer
    return offer


def visitor_may_see(request: Request, book_id: BookId | str) -> bool:
    if is_student(request):
        student = request.state.student
        return str(book_id) in request.app.state.classes.usable_books(student.class_id)
    if not is_visitor(request):
        return True
    if is_teacher(request) and offer_of(request).is_offered_to_classes(str(book_id)):
        return True
    return offer_of(request).is_offered_to_public(str(book_id))


def refuse_hidden_book(request: Request, book_id: BookId | str) -> None:
    if not visitor_may_see(request, book_id):
        raise HTTPException(status_code=404)
    request.state.trial = _trial_of(request, book_id)


def trial_class(request: Request) -> Classroom | None:
    """The class a teacher tries a book for (?class=...): the chat then has the model, the budget and the rules of that class, and
    keeps nothing. Known once refuse_hidden_book has looked at the book."""
    trial: Classroom | None = getattr(request.state, "trial", None)
    return trial


def _trial_of(request: Request, book_id: BookId | str) -> Classroom | None:
    class_id = request.query_params.get("class")
    if class_id is None or not is_teacher(request):
        return None
    classes = request.app.state.classes
    classroom: Classroom | None = classes.owned(request.state.teacher.id, class_id)
    if classroom is None or str(book_id) not in classes.usable_books(class_id):
        raise HTTPException(status_code=404)
    return classroom


def class_chat_state(request: Request, class_id: str) -> ClassChatState:
    chat = request.app.state.class_chat
    chat.clock = request.app.state.clock
    chat.budgets.clock = request.app.state.clock
    state: ClassChatState = chat.state(class_id)
    return state


def guest_chat_available(request: Request, book_id: BookId | str) -> bool:
    """For a visitor, a teacher or a student. A teacher also opens the books offered to classes only: those are tried from a class,
    never with the model and the budget of the public."""
    if is_student(request):
        return student_chat_available(request)
    trial = trial_class(request)
    if trial is not None:
        return class_chat_state(request, trial.id).on
    return visitor_chat_available(request) and offer_of(request).is_offered_to_public(str(book_id))


def visitor_chat_available(request: Request) -> bool:
    if not offer_of(request).public_chat_available():
        return False
    moderator = getattr(request.app.state, "moderator", None)
    ready = getattr(moderator, "ready", None)
    return bool(ready()) if callable(ready) else False


def student_chat_available(request: Request) -> bool:
    """The chat page stays open so the next message can read ClassChat.state and, if the class is closed, sign out."""
    return getattr(request.state, "student", None) is not None


def open_talks(request: Request, book_id: BookId | str) -> dict[int, StoredConversation]:
    """The last conversation a student can go on with, for each character of a book. Nobody else has any: a visitor is known by a
    cookie only, and may share the computer."""
    if not is_student(request):
        return {}
    talks: dict[int, StoredConversation] = {}
    for talk in request.app.state.conversations.of_student(request.state.student.id):
        if talk.book_id == str(book_id) and not talk.blocked:
            talks.setdefault(talk.character_position, talk)
    return talks
