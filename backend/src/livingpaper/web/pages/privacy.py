"""The public privacy page of platform mode: what is kept, how long, and who reads it."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import Response

from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/privacy")
def privacy_page(request: Request) -> Response:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)
    return templates_of(request).response(request, "privacy.html", {})
