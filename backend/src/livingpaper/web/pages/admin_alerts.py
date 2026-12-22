"""The admin page of kill switch alerts. Visitors and anyone without the admin session cannot reach it."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/admin/alerts")
def alert_list(request: Request) -> Response:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)
    alerts = request.app.state.alerts.list_newest()
    context = {
        "alerts": [alert for alert in alerts if alert.admin_handled_at is None],
        "handled": [alert for alert in alerts if alert.admin_handled_at is not None],
    }
    return templates_of(request).response(request, "admin_alerts.html", context)


@router.post("/admin/alerts/{alert_id}/handled")
def alert_handled(request: Request, alert_id: str) -> Response:
    if request.app.state.settings.mode != "platform" or not request.app.state.alerts.handled_by_admin(alert_id):
        raise HTTPException(status_code=404)
    return RedirectResponse("/admin/alerts", status_code=302)
