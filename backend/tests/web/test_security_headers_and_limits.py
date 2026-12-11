"""What every answer says to the browser about its safety, and the size of the requests that send no file."""

from fastapi.testclient import TestClient

from livingpaper.web.upload_limit import MAX_OTHER_REQUEST_BYTES
from tests.web.conftest import AppFactory


def test_pages_and_files_may_not_be_framed_by_another_site_nor_sniffed(client: TestClient) -> None:
    for address in ("/", "/settings", "/css/tokens.css", "/no-such-page"):
        headers = client.get(address).headers

        assert headers["x-frame-options"] == "SAMEORIGIN", address
        assert headers["x-content-type-options"] == "nosniff", address


def test_a_form_larger_than_any_form_is_refused_before_it_is_read(make_app: AppFactory) -> None:
    with TestClient(make_app(), follow_redirects=False) as client:
        answer = client.post("/settings?handler=Connect", content=b"a" * (MAX_OTHER_REQUEST_BYTES + 1))

    assert answer.status_code == 413


def test_a_message_of_the_chat_at_its_own_limit_is_not_refused_by_the_general_one() -> None:
    from livingpaper.web.pages.chat import MAX_BODY_BYTES

    assert MAX_BODY_BYTES < MAX_OTHER_REQUEST_BYTES
