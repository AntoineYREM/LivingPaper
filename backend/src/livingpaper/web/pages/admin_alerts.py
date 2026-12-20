"""The admin page of kill switch alerts. Visitors and anyone without the admin session cannot reach it."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import Response

from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/admin/alerts")
def alert_list(request: Request) -> Response:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)
    alerts = request.app.state.alerts.list_newest()
    return templates_of(request).response(request, "admin_alerts.html", {"alerts": alerts})
