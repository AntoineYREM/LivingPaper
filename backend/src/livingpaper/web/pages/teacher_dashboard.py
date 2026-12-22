"""A teacher's pages of one student, one conversation, a summary, and deletions."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.application.character_chat import is_conversation_id
from livingpaper.application.classes import Classroom
from livingpaper.application.conversations import StoredConversation
from livingpaper.application.students import Student
from livingpaper.application.summaries import SummaryRefusal, student_is_online, summary_is_stale
from livingpaper.application.teacher_account import teacher_session_is_valid
from livingpaper.application.teachers import TeacherAccount
from livingpaper.web.dates import paris_stamp
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.teacher_session import TEACHER_COOKIE
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import is_admin

router = APIRouter()

REFUSAL_KEYS = {
    SummaryRefusal.CLASS_BUDGET: "teacherSummary.classBudget",
    SummaryRefusal.ALL_CLASSES_BUDGET: "teacherSummary.allClassesBudget",
    SummaryRefusal.TEACHER_DISABLED: "teacherSummary.teacherDisabled",
    SummaryRefusal.NO_MODEL: "teacherSummary.noModel",
    SummaryRefusal.FAILED: "teacherSummary.failed",
    SummaryRefusal.BUSY: "teacherSummary.busy",
}


@router.get("/teacher/classes/{class_id}/students/{student_id}")
def student_page(request: Request, class_id: str, student_id: str) -> Response:
    teacher = _dashboard_teacher(request)
    classroom, student = _owned_student(request, teacher, class_id, student_id)
    return _student(request, classroom, student, None)


@router.get("/teacher/classes/{class_id}/students/{student_id}/conversations/{conversation_id}")
def conversation_page(request: Request, class_id: str, student_id: str, conversation_id: str) -> Response:
    teacher = _dashboard_teacher(request)
    classroom, student, conversation = _owned_conversation(request, teacher, class_id, student_id, conversation_id)
    return _conversation(request, classroom, student, conversation, None)


@router.post("/teacher/classes/{class_id}/students/{student_id}/conversations/{conversation_id}/summarize")
async def summarize_conversation(request: Request, class_id: str, student_id: str, conversation_id: str) -> Response:
    teacher = _dashboard_teacher(request)
    classroom, student, _found = _owned_conversation(request, teacher, class_id, student_id, conversation_id)
    result = await request.app.state.summaries.summarize(teacher, class_id, student_id, conversation_id)
    if result.conversation is None:
        raise HTTPException(status_code=404)
    if result.refusal is None:
        return RedirectResponse(
            f"/teacher/classes/{class_id}/students/{student_id}/conversations/{conversation_id}",
            status_code=302,
        )
    if result.refusal == SummaryRefusal.BUSY and result.conversation.summary:
        return RedirectResponse(
            f"/teacher/classes/{class_id}/students/{student_id}/conversations/{conversation_id}",
            status_code=302,
        )
    t = localizer_of(request)
    return _conversation(request, classroom, student, result.conversation, t(REFUSAL_KEYS[result.refusal]))


@router.get("/teacher/classes/{class_id}/students/{student_id}/conversations/{conversation_id}/delete")
def confirm_delete_conversation(request: Request, class_id: str, student_id: str, conversation_id: str) -> Response:
    teacher = _dashboard_teacher(request)
    classroom, student, conversation = _owned_conversation(request, teacher, class_id, student_id, conversation_id)
    t = localizer_of(request)
    return templates_of(request).response(
        request,
        "teacher_confirm_delete.html",
        {
            "classroom": classroom,
            "student": student,
            "conversation": conversation,
            "title": t("teacherDelete.conversation"),
            "lead": t("teacherDelete.conversation.lead"),
            "action": (f"/teacher/classes/{class_id}/students/{student_id}/conversations/{conversation_id}/delete"),
            "cancel": f"/teacher/classes/{class_id}/students/{student_id}/conversations/{conversation_id}",
        },
    )


@router.post("/teacher/classes/{class_id}/students/{student_id}/conversations/{conversation_id}/delete")
def delete_conversation(request: Request, class_id: str, student_id: str, conversation_id: str) -> Response:
    teacher = _dashboard_teacher(request)
    _owned_conversation(request, teacher, class_id, student_id, conversation_id)
    request.app.state.conversations.delete(conversation_id)
    return RedirectResponse(f"/teacher/classes/{class_id}/students/{student_id}", status_code=302)


@router.get("/teacher/classes/{class_id}/students/{student_id}/delete-conversations")
def confirm_delete_all(request: Request, class_id: str, student_id: str) -> Response:
    teacher = _dashboard_teacher(request)
    classroom, student = _owned_student(request, teacher, class_id, student_id)
    t = localizer_of(request)
    return templates_of(request).response(
        request,
        "teacher_confirm_delete.html",
        {
            "classroom": classroom,
            "student": student,
            "conversation": None,
            "title": t("teacherDelete.student"),
            "lead": t("teacherDelete.student.lead"),
            "action": f"/teacher/classes/{class_id}/students/{student_id}/delete-conversations",
            "cancel": f"/teacher/classes/{class_id}/students/{student_id}",
        },
    )


@router.get("/teacher/classes/{class_id}/students/{student_id}/remove")
def confirm_remove_student(request: Request, class_id: str, student_id: str) -> Response:
    teacher = _dashboard_teacher(request)
    classroom, student = _owned_student(request, teacher, class_id, student_id)
    t = localizer_of(request)
    return templates_of(request).response(
        request,
        "teacher_confirm_delete.html",
        {
            "classroom": classroom,
            "student": student,
            "conversation": None,
            "title": t("teacherDelete.remove", name=student.name),
            "lead": t("teacherDelete.remove.lead"),
            "action": f"/teacher/classes/{class_id}/students/{student_id}/remove",
            "cancel": f"/teacher/classes/{class_id}",
        },
    )


@router.post("/teacher/classes/{class_id}/students/{student_id}/delete-conversations")
def delete_all_conversations(request: Request, class_id: str, student_id: str) -> Response:
    teacher = _dashboard_teacher(request)
    _owned_student(request, teacher, class_id, student_id)
    for conversation in request.app.state.conversations.of_student(student_id):
        request.app.state.conversations.delete(conversation.id)
    return RedirectResponse(f"/teacher/classes/{class_id}/students/{student_id}", status_code=302)


def teacher_alerts(request: Request, teacher_id: str, class_id: str | None = None) -> list[dict[str, object]]:
    class_ids = {item.id for item in request.app.state.classes.of_teacher(teacher_id)}
    if class_id is not None:
        class_ids = {class_id} if class_id in class_ids else set()
    rows: list[dict[str, object]] = []
    for alert in request.app.state.alerts.list_newest():
        if alert.class_id not in class_ids:
            continue
        conversation = request.app.state.conversations.get(alert.conversation_id)
        if conversation is None or conversation.student_id is None or conversation.class_id is None:
            continue
        rows.append(
            {
                "alert": alert,
                "href": (
                    f"/teacher/classes/{conversation.class_id}/students/{conversation.student_id}/conversations/{conversation.id}"
                ),
                "when": paris_stamp(alert.created_at),
            }
        )
    return rows


def student_rows(request: Request, class_id: str) -> list[dict[str, object]]:
    now = request.app.state.clock.now()
    rows = []
    for student in request.app.state.students.of_class(class_id):
        rows.append(
            {
                "student": student,
                "online": student_is_online(student.last_message_at, now),
                "last": None if student.last_message_at is None else paris_stamp(student.last_message_at),
                "href": f"/teacher/classes/{class_id}/students/{student.id}",
            }
        )
    return rows


def _dashboard_teacher(request: Request) -> TeacherAccount:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)
    if is_admin(request):
        raise HTTPException(status_code=404)
    teacher = teacher_session_is_valid(request.app.state.teachers, request.app.state.clock, request.cookies.get(TEACHER_COOKIE))
    if teacher is None:
        raise HTTPException(status_code=404)
    return teacher


def _owned_student(request: Request, teacher: TeacherAccount, class_id: str, student_id: str) -> tuple[Classroom, Student]:
    if not request.app.state.summaries.student_owned(teacher.id, class_id, student_id):
        raise HTTPException(status_code=404)
    classroom = request.app.state.classes.owned(teacher.id, class_id)
    student = request.app.state.students.get(student_id)
    if classroom is None or student is None:
        raise HTTPException(status_code=404)
    return classroom, student


def _owned_conversation(
    request: Request, teacher: TeacherAccount, class_id: str, student_id: str, conversation_id: str
) -> tuple[Classroom, Student, StoredConversation]:
    if not is_conversation_id(conversation_id):
        raise HTTPException(status_code=404)
    found = request.app.state.summaries.owned(teacher.id, class_id, student_id, conversation_id)
    if found is None:
        raise HTTPException(status_code=404)
    classroom, student = _owned_student(request, teacher, class_id, student_id)
    return classroom, student, found


def _student(request: Request, classroom: Classroom, student: Student, error: str | None) -> Response:
    groups: dict[tuple[str, str, int], list[StoredConversation]] = {}
    for conversation in request.app.state.conversations.of_student(student.id):
        key = (conversation.book_title, conversation.character_name, conversation.character_position)
        groups.setdefault(key, []).append(conversation)
    grouped = [{"book": key[0], "character": key[1], "conversations": items} for key, items in groups.items()]
    return templates_of(request).response(
        request,
        "teacher_student.html",
        {"classroom": classroom, "student": student, "groups": grouped, "error": error},
    )


def _conversation(
    request: Request,
    classroom: Classroom,
    student: Student,
    conversation: StoredConversation,
    notice: str | None,
) -> Response:
    return templates_of(request).response(
        request,
        "teacher_conversation.html",
        {
            "classroom": classroom,
            "student": student,
            "conversation": conversation,
            "stale": summary_is_stale(conversation),
            "notice": notice,
            "when": paris_stamp(conversation.updated_at),
        },
    )
