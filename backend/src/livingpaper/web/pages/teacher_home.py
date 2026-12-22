"""The pages of a signed-in teacher: the list of classes, one class, and its settings."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.application.classes import Classroom
from livingpaper.application.removal import remove_class
from livingpaper.application.teacher_account import teacher_session_is_valid
from livingpaper.application.teachers import TeacherAccount
from livingpaper.domain.book import BookId
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.teacher_dashboard import student_rows, student_view, teacher_alerts
from livingpaper.web.teacher_session import TEACHER_COOKIE
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import is_admin

router = APIRouter()


@router.get("/teacher")
def teacher_home(request: Request) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request)
    return _home(request, teacher.id, None)


@router.post("/teacher/classes")
async def create_class(request: Request) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request, mutating=True)
    form = await request.form()
    name = _text(form.get("name"))
    books = [str(value) for value in form.getlist("book")]
    informed = form.get("informed") == "1"
    created = request.app.state.classes.create(teacher.id, name, books, informed)
    if created is None:
        t = localizer_of(request)
        error = t("teacherHome.error.informed") if not informed else t("teacherHome.error.create")
        if informed and not name.strip():
            error = t("teacherHome.error.name")
        return _home(request, teacher.id, error, typed_name=name, typed_books=books, typed_informed=informed)
    return RedirectResponse(f"/teacher/classes/{created.id}", status_code=302)


@router.get("/teacher/classes/{class_id}")
def class_page(request: Request, class_id: str) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request)
    classroom = request.app.state.classes.owned(teacher.id, class_id)
    if classroom is None:
        raise HTTPException(status_code=404)
    return _class(request, classroom, None)


@router.get("/teacher/classes/{class_id}/settings")
def class_settings(request: Request, class_id: str) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request)
    classroom = request.app.state.classes.owned(teacher.id, class_id)
    if classroom is None:
        raise HTTPException(status_code=404)
    return _settings(request, classroom, None)


@router.post("/teacher/classes/{class_id}")
async def edit_class(request: Request, class_id: str) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request, mutating=True)
    classroom = request.app.state.classes.owned(teacher.id, class_id)
    if classroom is None:
        raise HTTPException(status_code=404)
    form = await request.form()
    name = _text(form.get("name"))
    books = [str(value) for value in form.getlist("book")]
    if not request.app.state.classes.update(teacher.id, class_id, name, books):
        t = localizer_of(request)
        return _settings(request, classroom, t("teacherClass.error.edit"), typed_name=name, typed_books=books)
    return RedirectResponse(f"/teacher/classes/{class_id}", status_code=302)


@router.get("/teacher/classes/{class_id}/delete")
def confirm_delete_class(request: Request, class_id: str) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request)
    classroom = request.app.state.classes.owned(teacher.id, class_id)
    if classroom is None:
        raise HTTPException(status_code=404)
    t = localizer_of(request)
    return templates_of(request).response(
        request,
        "confirm_delete.html",
        {
            "title": t("teacherDelete.class", name=classroom.name),
            "lead": t("teacherDelete.class.lead"),
            "action": f"/teacher/classes/{class_id}/delete",
            "cancel": f"/teacher/classes/{class_id}/settings",
        },
    )


@router.post("/teacher/classes/{class_id}/delete")
def delete_class(request: Request, class_id: str) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request, mutating=True)
    state = request.app.state
    if state.classes.owned(teacher.id, class_id) is None:
        raise HTTPException(status_code=404)
    remove_class(state.classes.store, state.conversations, class_id)
    return RedirectResponse("/teacher", status_code=302)


@router.post("/teacher/classes/{class_id}/close")
def close_class(request: Request, class_id: str) -> Response:
    return _class_action(request, class_id, "close")


@router.post("/teacher/classes/{class_id}/reopen")
def reopen_class(request: Request, class_id: str) -> Response:
    return _class_action(request, class_id, "reopen")


@router.post("/teacher/classes/{class_id}/code")
def new_code(request: Request, class_id: str) -> Response:
    return _class_action(request, class_id, "code")


@router.post("/teacher/classes/{class_id}/students")
async def create_students(request: Request, class_id: str) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request, mutating=True)
    classroom = request.app.state.classes.owned(teacher.id, class_id)
    if classroom is None:
        raise HTTPException(status_code=404)
    form = await request.form()
    names = _text(form.get("names"))
    result = request.app.state.students.create_ahead(class_id, names.splitlines())
    if isinstance(result, str):
        t = localizer_of(request)
        errors = {"initial": t("student.error.initial"), "full": t("student.error.full")}
        return _class(request, classroom, errors.get(result, t("teacherClass.error.students")), typed_names=names)
    return RedirectResponse(f"/teacher/classes/{class_id}", status_code=302)


@router.post("/teacher/classes/{class_id}/students/{student_id}/code")
def student_new_code(request: Request, class_id: str, student_id: str) -> Response:
    return _student_action(request, class_id, student_id, "code")


@router.post("/teacher/classes/{class_id}/students/{student_id}/rename")
async def student_rename(request: Request, class_id: str, student_id: str) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request, mutating=True)
    classroom = request.app.state.classes.owned(teacher.id, class_id)
    if classroom is None:
        raise HTTPException(status_code=404)
    form = await request.form()
    problem = request.app.state.students.rename(class_id, student_id, _text(form.get("name")))
    if problem is not None:
        t = localizer_of(request)
        error = t("student.error.initial") if problem == "initial" else t("teacherClass.error.rename")
        student = request.app.state.students.get(student_id)
        if student is None or student.class_id != class_id:
            raise HTTPException(status_code=404)
        return student_view(request, classroom, student, error)
    return RedirectResponse(f"/teacher/classes/{class_id}/students/{student_id}", status_code=302)


@router.post("/teacher/classes/{class_id}/students/{student_id}/remove")
def student_remove(request: Request, class_id: str, student_id: str) -> Response:
    return _student_action(request, class_id, student_id, "remove")


@router.get("/teacher/classes/{class_id}/print")
def print_students(request: Request, class_id: str) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request)
    classroom = request.app.state.classes.owned(teacher.id, class_id)
    if classroom is None:
        raise HTTPException(status_code=404)
    students = request.app.state.students.of_class(class_id)
    return templates_of(request).response(
        request, "teacher_print.html", {"classroom": classroom, "students": students, "address": f"{request.url.netloc}/class"}
    )


def _student_action(request: Request, class_id: str, student_id: str, action: str) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request, mutating=True)
    if request.app.state.classes.owned(teacher.id, class_id) is None:
        raise HTTPException(status_code=404)
    students = request.app.state.students
    if action == "code":
        if students.new_code(class_id, student_id) is None:
            raise HTTPException(status_code=404)
        return RedirectResponse(f"/teacher/classes/{class_id}/students/{student_id}", status_code=302)
    if not students.remove(class_id, student_id):
        raise HTTPException(status_code=404)
    return RedirectResponse(f"/teacher/classes/{class_id}", status_code=302)


def _class_action(request: Request, class_id: str, action: str) -> Response:
    teacher = _teacher(request)
    if teacher is None:
        return _unsigned(request, mutating=True)
    classes = request.app.state.classes
    if classes.owned(teacher.id, class_id) is None:
        raise HTTPException(status_code=404)
    if action == "close":
        classes.close(teacher.id, class_id)
    elif action == "reopen":
        classes.reopen(teacher.id, class_id)
    else:
        classes.new_code(teacher.id, class_id)
    return RedirectResponse(f"/teacher/classes/{class_id}/settings", status_code=302)


def _teacher(request: Request) -> TeacherAccount | None:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)
    if is_admin(request):
        return None
    return teacher_session_is_valid(request.app.state.teachers, request.app.state.clock, request.cookies.get(TEACHER_COOKIE))


def _unsigned(request: Request, mutating: bool = False) -> Response:
    if is_admin(request) or mutating:
        raise HTTPException(status_code=404)
    return RedirectResponse("/sign-in", status_code=302)


def _home(
    request: Request,
    teacher_id: str,
    error: str | None,
    typed_name: str = "",
    typed_books: list[str] | None = None,
    typed_informed: bool = False,
) -> Response:
    teacher = request.app.state.teachers.get_account(teacher_id)
    classes = request.app.state.classes
    budgets = request.app.state.budgets
    budgets.clock = request.app.state.clock
    request.app.state.class_chat.clock = request.app.state.clock
    request.app.state.class_chat.budgets.clock = request.app.state.clock
    t = localizer_of(request)
    rows = []
    all_off = False
    for classroom in classes.of_teacher(teacher_id):
        state = request.app.state.class_chat.state(classroom.id)
        if state.reason == "all_classes_budget":
            all_off = True
        students = student_rows(request, classroom.id)
        rows.append(
            {
                "classroom": classroom,
                "students": len(students),
                "online": sum(1 for row in students if row["online"]),
                "chat_on": state.on,
                "chat_text": t(state.text_key) if state.text_key else "",
            }
        )
    return templates_of(request).response(
        request,
        "teacher_home.html",
        {
            "teacher": teacher,
            "classes": rows,
            "books": _book_choices(request, typed_books or []),
            "error": error,
            "typed_name": typed_name,
            "typed_informed": typed_informed,
            "all_off": all_off,
            "limit": budgets.class_limits().classes_per_teacher,
            "alerts": teacher_alerts(request, teacher_id),
        },
    )


def _class(request: Request, classroom: Classroom, error: str | None, typed_names: str = "") -> Response:
    request.app.state.class_chat.clock = request.app.state.clock
    t = localizer_of(request)
    state = request.app.state.class_chat.state(classroom.id)
    return templates_of(request).response(
        request,
        "teacher_class.html",
        {
            "classroom": classroom,
            "error": error,
            "typed_names": typed_names,
            "chat_on": state.on,
            "chat_text": t(state.text_key) if state.text_key else "",
            "books": [
                book for book in _book_choices(request, []) if book["id"] in request.app.state.classes.usable_books(classroom.id)
            ],
            "students": student_rows(request, classroom.id),
            "alerts": teacher_alerts(request, classroom.teacher_id, classroom.id),
        },
    )


def _settings(
    request: Request,
    classroom: Classroom,
    error: str | None,
    typed_name: str | None = None,
    typed_books: list[str] | None = None,
) -> Response:
    budgets = request.app.state.budgets
    budgets.clock = request.app.state.clock
    return templates_of(request).response(
        request,
        "teacher_class_settings.html",
        {
            "classroom": classroom,
            "books": _book_choices(request, typed_books if typed_books is not None else list(classroom.book_ids)),
            "error": error,
            "typed_name": typed_name if typed_name is not None else classroom.name,
            "spent": budgets.spent_by_class(classroom.id),
        },
    )


def _book_choices(request: Request, selected: list[str]) -> list[dict[str, object]]:
    chosen = set(selected)
    books: list[dict[str, object]] = []
    library = request.app.state.library
    for book_id in request.app.state.classes.offered_books():
        parsed = BookId.try_parse(book_id)
        found = None if parsed is None else library.find(parsed)
        title = found.book.title if found is not None else book_id
        books.append({"id": book_id, "title": title, "checked": book_id in chosen})
    return books


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""
