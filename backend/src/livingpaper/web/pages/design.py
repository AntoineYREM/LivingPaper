"""The design reference page (PAPER-16): the visual identity with sample content. It exists in development only; in production it
is not found, so its sample texts never reach a user and need no translation."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import Response

from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/design")
def design_page(request: Request) -> Response:
    if request.app.state.settings.environment != "development":
        raise HTTPException(status_code=404)
    return templates_of(request).response(request, "design.html")
