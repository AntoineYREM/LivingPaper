"""The REST API of Langfuse for what the traces do not carry (LangfuseApi in .NET): the dataset and its items, the scores, and the
timings of the chat calls for `latency`. Endpoints (https://api.reference.langfuse.com): GET and POST /v2/datasets, POST
/dataset-items (an item is created or updated by its id), POST /scores, GET /v2/observations. The address and the keys are user input
and secrets: redirects are not followed, there is a time limit, and an error says the status and what was being done, never the
answer of the server (it could repeat a key) nor the text of the exception (it holds the address)."""

import base64
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx2

from livingpaper.evals.files import EvalError
from livingpaper.evals.questions import EvalQuestion
from livingpaper.infrastructure.langchain_models import STREAM_NAME
from livingpaper.infrastructure.langfuse_tracing import LangfuseOptions

# The traces and the scores of the experiments are kept apart from the ones of the real chat, which are in the default environment.
ENVIRONMENT = "experiment"
_SCORE_BATCH_SIZE = 50
_OBSERVATION_PAGE_SIZE = 1000


def item_id(dataset_name: str, question_id: str) -> str:
    """Dataset item ids are unique in the whole project and cannot be reused by another dataset: the name of the dataset comes
    first."""
    return f"{dataset_name}--{question_id}"


@dataclass(frozen=True)
class Score:
    """A grade of the judge, attached to the root span of the try it grades. The id is stable (run, question, try): sending the same
    run again updates the scores instead of adding new ones."""

    id: str
    trace_id: str
    observation_id: str
    name: str
    value: float
    comment: str | None
    environment: str
    judge_prompt_version: str


@dataclass(frozen=True)
class ChatTiming:
    """How long one call of the model of the chat took, as Langfuse recorded it: from the request to the end of the streamed reply,
    and until the first piece of text arrived (None when not recorded)."""

    start: datetime
    model: str
    latency_seconds: float
    first_token_seconds: float | None


class LangfuseApi:
    def __init__(self, options: LangfuseOptions, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        token = base64.b64encode(f"{options.public_key}:{options.secret_key}".encode()).decode("ascii")
        self.client = httpx2.AsyncClient(
            base_url=options.base_url + "/api/public/",
            headers={"Authorization": f"Basic {token}"},
            timeout=httpx2.Timeout(30.0, connect=10.0),
            follow_redirects=False,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self.client.aclose()

    async def ensure_dataset(self, name: str, description: str) -> str:
        """The id of the dataset of this name: the existing one, or a new one. Run again, it finds the same."""
        status, body = await self._send("GET", f"v2/datasets/{quote(name, safe='')}")
        if status == 404:
            status, body = await self._send("POST", "v2/datasets", {"name": name, "description": description})
        _require(status, "creating the dataset")
        try:
            found = json.loads(body).get("id")
        except (ValueError, AttributeError):
            found = None
        if not isinstance(found, str) or not found:
            raise EvalError("Langfuse answered the dataset with something unexpected.")
        return found

    async def upsert_item(self, dataset_name: str, question: EvalQuestion) -> None:
        """The question as an item of the dataset. The id is stable, so sending it again updates the item."""
        status, _ = await self._send(
            "POST",
            "dataset-items",
            {
                "id": item_id(dataset_name, question.id),
                "datasetName": dataset_name,
                "input": question.input,
                "expectedOutput": question.expected_output,
                "metadata": {"category": question.category, "questionId": question.id},
            },
        )
        _require(status, "sending a question")

    async def post_scores(self, scores: Sequence[Score]) -> None:
        for start in range(0, len(scores), _SCORE_BATCH_SIZE):
            body = [
                {
                    "id": score.id,
                    "traceId": score.trace_id,
                    "observationId": score.observation_id,
                    "name": score.name,
                    "value": score.value,
                    "dataType": "NUMERIC",
                    "comment": score.comment,
                    "environment": score.environment,
                    "metadata": {"judgePromptVersion": score.judge_prompt_version},
                }
                for score in scores[start : start + _SCORE_BATCH_SIZE]
            ]
            status, answer = await self._send("POST", "scores", body)
            _require(status, "sending the scores")
            if status == 207:
                _require_all_accepted(answer)

    async def chat_timings(self, since: datetime) -> list[ChatTiming]:
        """The timing of every call of the model of the chat made since a date, in the environment of the experiments (the judge's
        calls have another name and are left out). Read page after page: Langfuse gives a cursor to ask for the next one."""
        timings: list[ChatTiming] = []
        cursor: str | None = None
        while True:
            parameters = {
                "type": "GENERATION",
                "name": STREAM_NAME,
                "environment": ENVIRONMENT,
                "fromStartTime": since.astimezone(UTC).isoformat().replace("+00:00", "Z"),
                "limit": str(_OBSERVATION_PAGE_SIZE),
                "fields": "core,basic,time,model",
            }
            if cursor is not None:
                parameters["cursor"] = cursor
            status, body = await self._send("GET", "v2/observations", params=parameters)
            _require(status, "reading the timings of the answers")
            cursor = _read_timings(body, timings)
            if cursor is None:
                return timings

    async def _send(self, method: str, path: str, body: Any = None, params: dict[str, str] | None = None) -> tuple[int, str]:
        try:
            response = await self.client.request(method, path, json=body, params=params)
        except httpx2.HTTPError:
            raise EvalError("Langfuse could not be reached: check LANGFUSE_BASE_URL and that Langfuse is running.") from None
        return response.status_code, response.text


def _require(status: int, doing: str) -> None:
    if 200 <= status < 300:
        return
    if status in (401, 403):
        raise EvalError(
            f"Langfuse refused the keys (HTTP {status}) while {doing}: check LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY."
        )
    raise EvalError(f"Langfuse answered HTTP {status} while {doing}.")


def _require_all_accepted(body: str) -> None:
    """207: some scores were accepted and some not. Only the counts are reported: the messages come from the server."""
    try:
        rejected = json.loads(body).get("rejected")
    except (ValueError, AttributeError):
        raise EvalError("Langfuse answered the scores with a status 207 that could not be read.") from None
    count = len(rejected) if isinstance(rejected, list) else rejected
    if isinstance(count, int) and count > 0:
        raise EvalError(f"Langfuse rejected {count} of the scores.")


def _read_timings(body: str, timings: list[ChatTiming]) -> str | None:
    """Adds the timings of a page to the list and returns the cursor of the next page, or None on the last one. A call with no
    usable time (not finished, for example) is left out."""
    try:
        root = json.loads(body)
        items = root["data"]
        for item in items:
            start, model, latency = item.get("startTime"), item.get("model"), item.get("latency")
            if not isinstance(start, str) or not isinstance(model, str) or not _is_number(latency):
                continue
            first = item.get("timeToFirstToken")
            timings.append(
                ChatTiming(
                    datetime.fromisoformat(start.replace("Z", "+00:00")),
                    model,
                    float(latency),
                    float(first) if _is_number(first) else None,
                )
            )
        cursor = (root.get("meta") or {}).get("cursor")
    except (ValueError, KeyError, TypeError, AttributeError):
        raise EvalError("Langfuse answered the timings with something unexpected.") from None
    return cursor if items and isinstance(cursor, str) and cursor else None


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)
