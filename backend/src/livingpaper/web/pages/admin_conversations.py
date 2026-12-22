"""The admin pages of stored conversations: the list, one conversation in full, and its deletion."""

from fastapi import APIRouter, HTTPException, Request
from starlette.responses import RedirectResponse, Response

from livingpaper.application.character_chat import is_conversation_id
from livingpaper.web.pages.common import is_handler
from livingpaper.web.templating import templates_of

router = APIRouter()


@router.get("/admin/conversations")
def conversation_list(request: Request, page: str = "1") -> Response:
    _platform_only(request)
    # Short enough for the arithmetic of any database.
    number = int(page) if page.isascii() and page.isdigit() and len(page) <= 6 and int(page) else 1
    conversations, more = request.app.state.conversations.page(number)
    context = {"conversations": conversations, "newer": number - 1, "older": number + 1 if more else 0}
    return templates_of(request).response(request, "admin_conversations.html", context)


@router.get("/admin/conversations/{conversation_id}")
def conversation_detail(request: Request, conversation_id: str) -> Response:
    _platform_only(request)
    found = _conversation(request, conversation_id)
    return templates_of(request).response(request, "admin_conversation.html", {"conversation": found})


@router.post("/admin/conversations/{conversation_id}")
async def conversation_delete(request: Request, conversation_id: str, handler: str | None = None) -> Response:
    _platform_only(request)
    if not is_handler(handler, "Delete"):
        raise HTTPException(status_code=400)
    _conversation(request, conversation_id)
    request.app.state.conversations.delete(conversation_id)
    return RedirectResponse("/admin/conversations", status_code=302)


def _platform_only(request: Request) -> None:
    if request.app.state.settings.mode != "platform":
        raise HTTPException(status_code=404)


def _conversation(request: Request, conversation_id: str) -> object:
    if not is_conversation_id(conversation_id):
        raise HTTPException(status_code=404)
    found = request.app.state.conversations.get(conversation_id)
    if found is None:
        raise HTTPException(status_code=404)
    return found
