"""A teacher's pages of one student, one conversation, a summary, and deletions."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.application.alerts import Alert
from livingpaper.application.character_chat import is_conversation_id
from livingpaper.application.classes import Classroom
from livingpaper.application.conversations import StoredConversation
from livingpaper.application.students import Student
from livingpaper.application.summaries import SummaryRefusal, student_is_online, summary_is_stale
from livingpaper.application.teacher_account import teacher_session_is_valid
from livingpaper.application.teachers import TeacherAccount
from livingpaper.web.localization.middleware import localizer_of
from livingpaper.web.pages.language import is_local_url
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
    return student_view(request, classroom, student, None)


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
    _owned_conversation(request, teacher, class_id, student_id, conversation_id)
    t = localizer_of(request)
    return templates_of(request).response(
        request,
        "confirm_delete.html",
        {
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
    _owned_student(request, teacher, class_id, student_id)
    t = localizer_of(request)
    return templates_of(request).response(
        request,
        "confirm_delete.html",
        {
            "title": t("teacherDelete.student"),
            "lead": t("teacherDelete.student.lead"),
            "action": f"/teacher/classes/{class_id}/students/{student_id}/delete-conversations",
            "cancel": f"/teacher/classes/{class_id}/students/{student_id}",
        },
    )


@router.get("/teacher/classes/{class_id}/students/{student_id}/remove")
def confirm_remove_student(request: Request, class_id: str, student_id: str) -> Response:
    teacher = _dashboard_teacher(request)
    _, student = _owned_student(request, teacher, class_id, student_id)
    t = localizer_of(request)
    return templates_of(request).response(
        request,
        "confirm_delete.html",
        {
            "title": t("teacherDelete.remove", name=student.name),
            "lead": t("teacherDelete.remove.lead"),
            "action": f"/teacher/classes/{class_id}/students/{student_id}/remove",
            "cancel": f"/teacher/classes/{class_id}/students/{student_id}",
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
    """The alerts a teacher has not handled yet, of all their classes or of one."""
    class_ids = {item.id for item in request.app.state.classes.of_teacher(teacher_id)}
    if class_id is not None:
        class_ids = {class_id} if class_id in class_ids else set()
    return [
        row
        for alert in request.app.state.alerts.list_newest()
        if alert.class_id in class_ids and alert.teacher_handled_at is None and (row := _alert_row(request, alert)) is not None
    ]


def _alert_row(request: Request, alert: Alert) -> dict[str, object] | None:
    conversation = request.app.state.conversations.get(alert.conversation_id)
    if conversation is None or conversation.student_id is None or conversation.class_id is None:
        return None
    student = request.app.state.students.get(conversation.student_id)
    return {
        "alert": alert,
        "student": "" if student is None else student.name,
        "href": f"/teacher/classes/{conversation.class_id}/students/{conversation.student_id}/conversations/{conversation.id}",
    }


@router.post("/teacher/classes/{class_id}/alerts/{alert_id}/handled")
async def alert_handled(request: Request, class_id: str, alert_id: str) -> Response:
    teacher = _dashboard_teacher(request)
    if request.app.state.classes.owned(teacher.id, class_id) is None:
        raise HTTPException(status_code=404)
    if not request.app.state.alerts.handled_by_teacher(alert_id, class_id):
        raise HTTPException(status_code=404)
    back = (await request.form()).get("back")
    # Only to the pages that show alerts: the address comes from the form.
    known = isinstance(back, str) and is_local_url(back) and (back == "/teacher" or back.startswith("/teacher/classes/"))
    return RedirectResponse(str(back) if known else "/teacher", status_code=302)


def student_rows(request: Request, class_id: str) -> list[dict[str, object]]:
    now = request.app.state.clock.now()
    rows = []
    for student in request.app.state.students.of_class(class_id):
        rows.append(
            {
                "student": student,
                "online": student_is_online(student.last_message_at, now),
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


def student_view(request: Request, classroom: Classroom, student: Student, error: str | None) -> Response:
    return templates_of(request).response(
        request,
        "teacher_student.html",
        {
            "classroom": classroom,
            "student": student,
            "conversations": request.app.state.conversations.of_student(student.id),
            "error": error,
        },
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
            "alerts": [
                row
                for alert in request.app.state.alerts.list_newest()
                if alert.conversation_id == conversation.id and (row := _alert_row(request, alert)) is not None
            ],
        },
    )
