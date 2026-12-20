"""The base of every browser test: the application on a real port with its own empty data directory, a fake language model it can
reach, and a Chromium page that looks at it. Nothing is shared between two tests, except the browser program. As in the .NET
end-to-end tests."""

import contextlib
import gc
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Generator, Iterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from fastapi import FastAPI
from playwright.sync_api import Browser, Page, Playwright, expect, sync_playwright

from livingpaper.web.app import create_app
from livingpaper.web.config import Settings
from tests.e2e import book_file
from tests.e2e.fake_llm import FakeLlm

EXAMPLES = Path(__file__).parent / "examples"
DESKTOP: dict[str, Any] = {"viewport": {"width": 1280, "height": 800}}
PHONE: dict[str, Any] = {
    "viewport": {"width": 390, "height": 844},
    "device_scale_factor": 2,
    "is_mobile": True,
    "has_touch": True,
}


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item, call: pytest.CallInfo[None]
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    report = yield
    if report.when == "call":
        item.stash[FAILED] = report.failed
    return report


FAILED = pytest.StashKey[bool]()


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    # The server of a test stops with the connections of the browser still open, and the pipes to the driver of Playwright are
    # closed by the garbage collector after its event loop: the sockets left are those of the test harness, not of the
    # application, whose resources the other tests check (warnings are errors there).
    for item in items:
        if item.path.parent == Path(__file__).parent:
            item.add_marker(pytest.mark.filterwarnings("ignore::ResourceWarning"))
            item.add_marker(pytest.mark.filterwarnings("ignore::pytest.PytestUnraisableExceptionWarning"))


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item) -> Generator[None, None, None]:
    yield
    # Collect after the fixtures of a browser test, while its warnings are ignored, so a socket of the harness is not
    # finalized later during a persistence or web test.
    if item.path.parent == Path(__file__).parent:
        gc.collect()


# For each file of tests, not for the session: the sync API of Playwright keeps an event loop running in the main thread while
# it is started, and the other tests (asyncio.run) could not run after it.
@pytest.fixture(scope="module")
def playwright() -> Iterator[Playwright]:
    # Chromium is installed by the first test if it is missing (about 130 MB, once). On a Linux machine with none of the libraries
    # it needs (a CI runner, a container), E2E_INSTALL_DEPS=1 installs them too; CI sets it itself.
    with_deps = os.environ.get("E2E_INSTALL_DEPS") == "1" or os.environ.get("CI") == "true"
    command = [sys.executable, "-m", "playwright", "install", *(["--with-deps"] if with_deps else []), "chromium"]
    subprocess.run(command, check=True, capture_output=True)  # noqa: S603 - a fixed command
    # The default of 5 seconds is short for an analysis that the page follows by polling.
    expect.set_options(timeout=30_000)
    with sync_playwright() as started:
        yield started
    gc.collect()
    gc.collect()


@pytest.fixture(scope="module")
def browser(playwright: Playwright) -> Iterator[Browser]:
    launched = playwright.chromium.launch(headless=True)
    yield launched
    launched.close()


@pytest.fixture
def llm() -> Iterator[FakeLlm]:
    fake = FakeLlm()
    yield fake
    fake.close()


def start_uvicorn(app: FastAPI) -> tuple[uvicorn.Server, threading.Thread, str]:
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started:
        if time.monotonic() > deadline or not thread.is_alive():
            raise RuntimeError("The application did not start.")
        time.sleep(0.02)
    port = server.servers[0].sockets[0].getsockname()[1]
    return server, thread, f"http://127.0.0.1:{port}"


def stop_uvicorn(server: uvicorn.Server, thread: threading.Thread, app: FastAPI | None = None) -> None:
    """Stops the test server and closes its sockets before another test can see them."""
    server.should_exit = True
    thread.join(timeout=20)
    if thread.is_alive():
        server.force_exit = True
        thread.join(timeout=5)
    deadline = time.monotonic() + 5
    while server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    for started in list(server.servers):
        for sock in started.sockets:
            with contextlib.suppress(OSError):
                sock.close()
    database = getattr(getattr(app, "state", None), "database", None)
    dispose = getattr(database, "dispose", None)
    if callable(dispose):
        dispose()
    gc.collect()


@pytest.fixture
def app_url(tmp_path: Path) -> Iterator[str]:
    """The application, started for real in a thread: its data are a temporary folder, its examples those of tests/e2e/examples."""
    app = create_app(Settings(data_directory=tmp_path / "data", examples_directory=EXAMPLES, environment="production"))
    server, thread, url = start_uvicorn(app)
    yield url
    stop_uvicorn(server, thread, app)


@pytest.fixture
def context_options() -> dict[str, Any]:
    """The window of the browser. A module of tests on a phone, or without script, overrides it."""
    return DESKTOP


@pytest.fixture
def page(request: pytest.FixtureRequest, browser: Browser, app_url: str, context_options: dict[str, Any]) -> Iterator[Page]:
    context = browser.new_context(base_url=app_url, locale="en-US", **context_options)
    context.tracing.start(screenshots=True, snapshots=True, sources=False)
    opened = context.new_page()
    opened.set_default_timeout(30_000)
    yield opened
    try:
        if request.node.stash.get(FAILED, False):
            # A screenshot and a trace (open it with `playwright show-trace`) for the artifacts of the CI.
            folder = Path(os.environ.get("E2E_ARTIFACTS") or Path(__file__).parents[2] / "e2e-artifacts") / re.sub(
                r"[^\w.-]", "_", request.node.name
            )
            folder.mkdir(parents=True, exist_ok=True)
            opened.screenshot(path=folder / "screenshot.png", full_page=True)
            context.tracing.stop(path=folder / "trace.zip")
        else:
            context.tracing.stop()
    finally:
        context.close()


class Journey:
    """What every scenario does at some point."""

    def __init__(self, page: Page, llm: FakeLlm) -> None:
        self.page = page
        self.llm = llm

    def connect_the_fake_provider(self, name: str = "Fake provider") -> None:
        """Connects the fake provider as a server of one's own: the page of its models opens."""
        self.page.goto("/settings?add=other")
        self.page.locator("#add-name").fill(name)
        self.page.locator("#add-url").fill(self.llm.base_url)
        self.page.locator("#add-key").fill("test-key-not-a-secret")
        self.page.get_by_role("button", name="Connect and see the models").click()
        expect(self.page).to_have_url(re.compile("/settings/providers/"))

    def add_the_fake_model(self) -> None:
        """Keeps the fake language model, which fills the analysis and the chat."""
        self.connect_the_fake_provider()
        self.page.get_by_role("button", name="Keep fake-model").click()
        expect(self.page.get_by_text("fake-model was kept.")).to_be_visible()

    def send_the_test_book(self) -> None:
        """Sends the test EPUB from the page "Add a book". The page of the book opens."""
        self.page.goto("/add")
        self.page.locator("#book-file").set_input_files(
            {"name": book_file.FILE_NAME, "mimeType": "application/epub+zip", "buffer": book_file.build()}
        )
        self.page.get_by_role("button", name="Add the book").click()
        expect(self.page).to_have_url(re.compile("/books/"))

    def open_the_example(self, title: str = "Le Malade imaginaire") -> None:
        self.page.goto("/examples")
        self.page.get_by_role("link", name=title).first.click()
        expect(self.page.locator("h1")).to_have_text(title)

    def open_the_chat_of_the_first_character(self) -> None:
        self.page.get_by_role("link", name=re.compile(r"^Chat( with .*)?$")).first.click()
        expect(self.page.locator("#chat-message")).to_be_visible()

    def say(self, message: str) -> None:
        self.page.locator("#chat-message").fill(message)
        self.page.get_by_role("button", name="Send").click()

    def overflow_x(self) -> int:
        return int(self.page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth"))

    def overflow_y(self) -> int:
        return int(self.page.evaluate("document.documentElement.scrollHeight - document.documentElement.clientHeight"))


@pytest.fixture
def journey(page: Page, llm: FakeLlm) -> Journey:
    return Journey(page, llm)
