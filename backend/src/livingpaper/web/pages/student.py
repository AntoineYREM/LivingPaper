"""The Class tab, a student's home, their conversations, and sign-out."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.application.conversations import StoredConversation
from livingpaper.application.students import JoinOutcome, Student
from livingpaper.domain.book import BookId
from livingpaper.web.drawings import Drawn, drawn
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.common import library_of
from livingpaper.web.student_session import STUDENT_COOKIE
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import is_admin, is_student, is_teacher

router = APIRouter()

RECENT_TALKS = 3


@router.get("/class")
def class_tab(request: Request) -> Response:
    _platform_only(request)
    if is_student(request):
        return RedirectResponse("/", status_code=302)
    return _join_page(request)


@router.post("/class")
async def class_join(request: Request) -> Response:
    _platform_only(request)
    if is_admin(request) or is_teacher(request):
        raise HTTPException(status_code=404)
    form = await request.form()
    class_code = _text(form.get("code"))
    name = _text(form.get("name"))
    result = request.app.state.students.join(class_code, name, _ip_hash(request))
    if result.outcome == JoinOutcome.CREATED and result.session_id and result.shown_code:
        response = templates_of(request).response(
            request,
            "student_code.html",
            {"name": result.name, "code": result.shown_code},
        )
        _set_cookie(request, response, result.session_id)
        return response
    if result.outcome == JoinOutcome.NEED_CODE:
        return _code_page(request, class_code, result.name)
    return _join_page(request, error=_join_error(request, result.outcome), typed_code=class_code, typed_name=name)


@router.get("/class/code")
def class_code_page(request: Request) -> Response:
    _platform_only(request)
    return RedirectResponse("/class", status_code=302)


@router.post("/class/code")
async def class_code_post(request: Request) -> Response:
    _platform_only(request)
    if is_admin(request) or is_teacher(request):
        raise HTTPException(status_code=404)
    form = await request.form()
    class_code = _text(form.get("class_code"))
    name = _text(form.get("name"))
    code = _text(form.get("student_code"))
    result = request.app.state.students.enter(class_code, name, code, _ip_hash(request))
    if result.outcome == JoinOutcome.SIGNED_IN and result.session_id:
        response = RedirectResponse("/", status_code=302)
        _set_cookie(request, response, result.session_id)
        return response
    return _code_page(request, class_code, name, error=_join_error(request, result.outcome))


@router.post("/class/sign-out")
def class_sign_out(request: Request) -> Response:
    _platform_only(request)
    request.app.state.students.sign_out(request.cookies.get(STUDENT_COOKIE))
    response = RedirectResponse("/class", status_code=302)
    response.delete_cookie(
        STUDENT_COOKIE,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )
    return response


@router.get("/class/conversations")
def student_conversations(request: Request) -> Response:
    student = _student(request)
    rows = request.app.state.conversations.of_student(student.id)
    return templates_of(request).response(
        request, "student_conversations.html", {"conversations": rows, "faces": _faces(request, rows)}
    )


def student_home(request: Request) -> Response:
    student = _student(request)
    library = library_of(request)
    books = []
    for book_id in request.app.state.classes.usable_books(student.class_id):
        parsed = BookId.try_parse(book_id)
        found = None if parsed is None else library.find(parsed)
        if found is not None:
            books.append(found.book)
    classroom = request.app.state.classes.store.get(student.class_id)
    talks = request.app.state.conversations.of_student(student.id)
    state = request.app.state.class_chat.state(student.class_id)
    return templates_of(request).response(
        request,
        "student_home.html",
        {
            "student": student,
            "classroom": classroom,
            "books": books,
            "conversations": talks[:RECENT_TALKS],
            "faces": _faces(request, talks[:RECENT_TALKS]),
            "more_conversations": len(talks) > RECENT_TALKS,
            "chat_text": localizer_of(request)(state.text_key) if state.text_key else "",
        },
    )


def _faces(request: Request, talks: list[StoredConversation]) -> dict[str, Drawn]:
    """How the characters of these conversations are drawn. A book or a character that is gone has no face."""
    library = library_of(request)
    language = localizer_of(request).language
    books = {
        book_id: library.find(parsed) for book_id in {talk.book_id for talk in talks} if (parsed := BookId.try_parse(book_id))
    }
    faces: dict[str, Drawn] = {}
    for talk in talks:
        found = books.get(talk.book_id)
        character = found and next((item for item in found.book.characters if item.position == talk.character_position), None)
        if found and character:
            faces[talk.id] = drawn(found.book, character, language)
    return faces


def _student(request: Request) -> Student:
    _platform_only(request)
    student = getattr(request.state, "student", None)
    if student is None:
        raise HTTPException(status_code=404)
    found: Student = student
    return found


def _platform_only(request: Request) -> None:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)


def _join_page(request: Request, error: str | None = None, typed_code: str = "", typed_name: str = "") -> Response:
    return templates_of(request).response(
        request,
        "student_join.html",
        {
            "error": error,
            "typed_code": typed_code,
            "typed_name": typed_name,
            "signed_in": is_admin(request) or is_teacher(request),
        },
    )


def _code_page(request: Request, class_code: str, name: str, error: str | None = None) -> Response:
    return templates_of(request).response(
        request,
        "student_enter.html",
        {"error": error, "class_code": class_code, "name": name},
    )


def _join_error(request: Request, outcome: JoinOutcome) -> str:
    t = localizer_of(request)
    keys = {
        JoinOutcome.NEED_INITIAL: "student.error.initial",
        JoinOutcome.BAD_NAME: "student.error.name",
        JoinOutcome.UNKNOWN_CLASS: "student.error.class",
        JoinOutcome.CLOSED: "student.error.closed",
        JoinOutcome.FULL: "student.error.full",
        JoinOutcome.WRONG_CODE: "student.error.code",
        JoinOutcome.LOCKED: "student.error.locked",
        JoinOutcome.LIMITED: "student.error.limited",
    }
    return t(keys.get(outcome, "student.error.class"))


def _set_cookie(request: Request, response: Response, session_id: str) -> None:
    response.set_cookie(
        STUDENT_COOKIE,
        session_id,
        path="/",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


def _ip_hash(request: Request) -> str:
    host = request.client.host if request.client is not None else "unknown"
    hashed: str = request.app.state.ip_hasher.hash_ip(host)
    return hashed


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""
