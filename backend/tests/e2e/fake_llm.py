"""A real HTTP server (on a free local port, in a thread) that plays an OpenAI-compatible provider, so the application under test
makes real requests and no request ever leaves the machine. It tells what is asked from the text of the prompt: the prompts are
those of data/prompts.json (the defaults), and the answers are the JSON that the analysis asks for. The same answers as the fake
of the .NET end-to-end tests."""

import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

FIRST_PIECE = "Good evening, "
LAST_PIECE = "traveller. Sit by the fire."
REPLY = FIRST_PIECE + LAST_PIECE
REFUSED = b'{"error":{"message":"Incorrect API key provided."}}'


class FakeLlm:
    def __init__(self) -> None:
        self.refuse_everything = False  # Every request is refused, as with a wrong key (HTTP 401).
        self.refuse_the_chat = False  # Only the chat is refused (the analysis still works).
        self.cut_the_chat = False  # The connection drops after the first piece of a reply of the chat.
        self.chat_requests = 0
        self._bodies: list[str] = []
        self._lock = threading.Lock()
        self._chat_gate = _opened()
        self._analysis_gate = _opened()
        self._closing = threading.Event()
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(self))
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        # What a user would type in the field "Address" of the settings.
        self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}/v1"

    @property
    def bodies(self) -> list[str]:
        """The requests to the chat endpoint, as text (non-ASCII letters as they are)."""
        with self._lock:
            return list(self._bodies)

    def last_chat_body(self) -> str:
        return next(body for body in reversed(self.bodies) if _is_chat(body))

    def hold_the_chat_after_the_first_piece(self) -> None:
        """The reply of the chat stops after its first piece until release: a test can see the reply half written."""
        self._chat_gate = threading.Event()

    def hold_the_analysis(self) -> None:
        """The analysis waits (its requests get no answer) until release: a test can see it running."""
        self._analysis_gate = threading.Event()

    def release(self) -> None:
        self._chat_gate.set()
        self._analysis_gate.set()

    def close(self) -> None:
        self._closing.set()
        self.release()
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)
        sock = getattr(self._server, "socket", None)
        if sock is not None:
            sock.close()

    # ---- What the handler calls ----

    def _wait(self, gate: threading.Event) -> None:
        while not gate.wait(0.05) and not self._closing.is_set():
            pass

    def _record(self, body: str) -> bool:
        try:
            text = json.dumps(json.loads(body), ensure_ascii=False)
        except ValueError:
            text = body
        is_chat = _is_chat(text)
        with self._lock:
            self._bodies.append(text)
            if is_chat:
                self.chat_requests += 1
        return is_chat


def _opened() -> threading.Event:
    gate = threading.Event()
    gate.set()
    return gate


def _is_chat(body: str) -> bool:
    """The chat is the only request whose first message is the system prompt that starts "You play"."""
    return "You play " in body


def _handler(llm: FakeLlm) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            pass

        def do_GET(self) -> None:
            if self.path != "/v1/models":
                self._send(404, b"{}")
            elif llm.refuse_everything:
                self._send(401, REFUSED)
            else:
                models = {
                    "object": "list",
                    "data": [
                        {"id": "other-model", "object": "model"},
                        {
                            "id": "fake-model",
                            "object": "model",
                            "pricing": {"prompt": "0.00000015", "completion": "0.00000015"},
                        },
                    ],
                }
                self._send(200, json.dumps(models).encode())

        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0"))).decode("utf-8")
            if self.path == "/v1/embeddings":
                # A vector for each text: the same for all, which is enough to find passages.
                count = len(json.loads(body)["input"])
                data = [{"object": "embedding", "index": index, "embedding": [1.0, 0.0]} for index in range(count)]
                self._send(
                    200,
                    json.dumps(
                        {"object": "list", "data": data, "usage": {"prompt_tokens": 7 * count, "total_tokens": 7 * count}}
                    ).encode(),
                )
                return
            if self.path != "/v1/chat/completions":
                self._send(404, b"{}")
                return
            is_chat = llm._record(body)
            if llm.refuse_everything or (is_chat and llm.refuse_the_chat):
                self._send(401, REFUSED)
                return
            streamed = json.loads(body).get("stream") is True
            if is_chat:
                self._chat(streamed)
            else:
                llm._wait(llm._analysis_gate)
                self._whole(_answer(body), streamed)

        def _chat(self, streamed: bool) -> None:
            if not streamed:
                self._whole(REPLY, False)
                return
            self._start_events()
            self._event(_chunk(FIRST_PIECE))
            llm._wait(llm._chat_gate)
            if llm.cut_the_chat:
                # No last chunk: the reader sees a connection that dropped in the middle of the reply.
                self.connection.shutdown(socket.SHUT_RDWR)
                self.close_connection = True
                return
            self._event(_chunk(LAST_PIECE))
            self._end_events()

        def _whole(self, text: str, streamed: bool) -> None:
            if streamed:
                self._start_events()
                self._event(_chunk(text))
                self._end_events()
                return
            completion = {
                "id": "c1",
                "object": "chat.completion",
                "created": 1,
                "model": "fake-model",
                "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160},
            }
            self._send(200, json.dumps(completion).encode())

        def _send(self, status: int, content: bytes) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def _start_events(self) -> None:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()

        def _event(self, data: str) -> None:
            payload = f"data: {data}\n\n".encode()
            self.wfile.write(f"{len(payload):x}\r\n".encode() + payload + b"\r\n")
            self.wfile.flush()

        def _end_events(self) -> None:
            self._event(_chunk(None, "stop"))
            self._event(
                json.dumps(
                    {
                        "id": "c1",
                        "object": "chat.completion.chunk",
                        "created": 1,
                        "model": "fake-model",
                        "choices": [],
                        "usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160},
                    }
                )
            )
            self._event("[DONE]")
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()

    return Handler


def _chunk(content: str | None, finish: str | None = None) -> str:
    delta = {} if content is None else {"content": content}
    return json.dumps(
        {
            "id": "c1",
            "object": "chat.completion.chunk",
            "created": 1,
            "model": "fake-model",
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
    )


def _answer(body: str) -> str:
    if "Reply with the single word" in body:
        return "pong"
    if "You choose the pictures of a book" in body:
        return json.dumps(
            {
                "landscape": {"year": 1900, "sky": "lune", "horizon": "mer", "subject": "phare", "foreground": "vagues"},
                "characters": [
                    {"position": 1, "palette": "nuit", "figure": {"chapeau": "fichu", "objet": "lanterne"}},
                    {"position": 2, "palette": "safran", "figure": {"chapeau": "casquette", "objet": "lettres"}},
                ],
            }
        )
    if "You write the first words" in body:
        opening = {
            1: ["Nobody comes here. It is very well lit, though.", "Did you row?"],
            2: ["I have a letter.", "Is it yours?"],
        }
        words = {
            position: {"role": "Islander", "opening": lines, "questions": ["Who writes to you?"]}
            for position, lines in opening.items()
        }
        return json.dumps({"characters": [{"position": position, "words": {"en": text}} for position, text in words.items()]})
    if "Summarize this conversation" in body:
        return "Talked about the play and the doctors."
    if "You are reading an excerpt" in body:
        together = ["Marguerite Voss", "Captain Alder"]
        return json.dumps(
            {
                "characters": [
                    {
                        "name": "Marguerite Voss",
                        "otherNames": ["Maggie"],
                        "role": "The keeper of the lighthouse.",
                        "personality": "Stubborn, tender, afraid of the sea.",
                        "speech": "Short sentences, dry humour.",
                        "events": "She writes to her brother and keeps the light on.",
                        "importance": 9,
                    },
                    {
                        "name": "Captain Alder",
                        "otherNames": [],
                        "role": "A retired sailor who brings the letters.",
                        "personality": "Gentle, talkative, proud of his past.",
                        "speech": "Sea words, long stories.",
                        "events": "He rows to the island each week.",
                        "importance": 6,
                    },
                ],
                "scenes": [
                    {
                        "summary": "Marguerite keeps the light on while a storm rises, and Captain Alder rows over with a letter.",
                        "present": together,
                    },
                ],
            }
        )
    if "Keep the " in body and "most important characters" in body:
        return json.dumps(
            {
                "characters": [
                    {
                        "name": "Marguerite Voss",
                        "shortDescription": "The stubborn keeper of a lighthouse who writes to her brother.",
                    },
                    {"name": "Captain Alder", "shortDescription": "A retired sailor who rows to the island with the letters."},
                ]
            }
        )
    if "Write the chat profile" in body:
        return (
            "Marguerite speaks in short, dry sentences and hides her fear of the sea behind jokes. She keeps the light of the "
            "lighthouse, writes every week to her brother, and trusts only Captain Alder, who brings the letters. She knows the "
            "whole story, to the last storm."
        )
    if "Write the story of the whole book, scene by scene" in body:
        return (
            "Scene 1. A storm rises over the island: Marguerite keeps the light on and Captain Alder rows over with a letter. "
            "Present: Marguerite Voss, Captain Alder."
        )
    if "Write its plot in English" in body:
        return "Marguerite keeps the light on through a storm, and Captain Alder rows over with a letter from her brother."
    if "summary of the atmosphere" in body:
        return "A lonely island at the end of the nineteenth century: gentle, melancholic, salt and lamp oil."
    return "ok"
