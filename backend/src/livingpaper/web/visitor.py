"""Who is looking, in platform mode: a visitor sees only the books offered to the public."""

from fastapi import HTTPException, Request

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
    return offer_of(request).is_offered_to_public(str(book_id))


def refuse_hidden_book(request: Request, book_id: BookId | str) -> None:
    if not visitor_may_see(request, book_id):
        raise HTTPException(status_code=404)


def visitor_chat_available(request: Request) -> bool:
    if not offer_of(request).public_chat_available():
        return False
    moderator = getattr(request.app.state, "moderator", None)
    ready = getattr(moderator, "ready", None)
    return bool(ready()) if callable(ready) else False


def student_chat_available(request: Request) -> bool:
    """The chat page stays open so the next message can read ClassChat.state and, if the class is closed, sign out."""
    return getattr(request.state, "student", None) is not None
