"""The first page of the admin of platform mode: what is left to do to open the site, what waits for an answer, and the spending."""

from dataclasses import dataclass

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import Response

from livingpaper.domain.offer import FEATURED_COUNT
from livingpaper.web.templating import templates_of
from livingpaper.web.visitor import offer_of

router = APIRouter()


@dataclass(frozen=True)
class Step:
    """One thing the site needs. title and why: keys of the translation files; why is said while the step is not done."""

    title: str
    why: str
    done: bool
    href: str | None


@router.get("/admin")
def dashboard(request: Request) -> Response:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)
    state = request.app.state
    budgets = state.budgets
    budgets.clock = state.clock
    steps = _steps(request)
    context = {
        "steps": steps,
        "left": sum(1 for step in steps if not step.done),
        "alerts": len(state.alerts.new_for_admin()),
        "requests": len(state.teachers.list_requests()),
        "today": budgets.today().cost,
        "site_budget": budgets.limits().site_per_day,
        "classes": budgets.spent_all_classes(),
        "classes_budget": budgets.class_limits().all_classes_per_month,
    }
    return templates_of(request).response(request, "admin_dashboard.html", context)


def _steps(request: Request) -> list[Step]:
    service = offer_of(request)
    offer = service.current()
    moderator = request.app.state.moderator
    return [
        Step(
            "admin.step.moderation", "admin.step.moderation.why", bool(getattr(moderator, "ready", lambda: False)()), "/settings"
        ),
        Step(
            "admin.step.publicModel",
            "admin.step.publicModel.why",
            service.public_chat_provider() is not None,
            "/admin/offer#models",
        ),
        Step("admin.step.books", "admin.step.books.why", bool(offer.public_book_ids), "/admin/offer#offer"),
        Step("admin.step.featured", "admin.step.featured.why", len(offer.featured) == FEATURED_COUNT, "/admin/offer#featured"),
        Step(
            "admin.step.classModel", "admin.step.classModel.why", service.class_chat_provider() is not None, "/admin/offer#models"
        ),
        Step("admin.step.classBooks", "admin.step.classBooks.why", bool(offer.class_book_ids), "/admin/offer#offer"),
        # Set on the server, not on a page.
        Step("admin.step.mails", "admin.step.mails.why", request.app.state.mail.is_on, None),
    ]
