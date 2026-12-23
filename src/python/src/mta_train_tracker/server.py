"""A small local HTTP API over the train cache, with FastAPI and Pydantic.

POST /search-arrivals
    {"station": "QUEENSBORO_PLAZA", "toward": "MANHATTAN", "lines": ["N", "W"], "within_minutes": 45}
GET /status

`station`, `toward` and `lines` are names from the Station, Borough and Line enums.
Only `station` is required. `direction`, the MTA's own N or S, also works; use it
where both directions stay in one borough, like the 1 train.

/search-arrivals reports its own cost, in milliseconds, in a standard Server-Timing header.
"""

import time
from dataclasses import asdict
from enum import Enum
from typing import Annotated

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError, WithJsonSchema
from starlette.exceptions import HTTPException

from mta_train_tracker.cache import TrainCache
from mta_train_tracker.lines import Borough, Direction, Line
from mta_train_tracker.stations import Station

PORT = 8900
MAX_BODY = 10_000  # bytes; a real search is under 200
NOT_READY = "still loading the first set of feeds"


def choices(values: list[str]) -> WithJsonSchema:
    """How the API docs describe a field that takes one of these strings."""
    return WithJsonSchema({"type": "string", "enum": values})


def by_name(enum: type[Enum]) -> BeforeValidator:
    """Accept a member's name, such as "QUEENS_PLAZA", rather than its value."""

    def find(name: object) -> Enum:
        if isinstance(name, str) and name in enum.__members__:
            return enum[name]
        raise ValueError(f"unknown {enum.__name__.lower()}: {name!r}")

    return BeforeValidator(find)


class SearchRequest(BaseModel):
    """The body of POST /search-arrivals."""

    # Extra fields are refused: a misspelled filter would otherwise be ignored and
    # return too many trains. Strict: "45" is not a number.
    model_config = ConfigDict(extra="forbid", strict=True)

    station: Annotated[Station, by_name(Station), choices(list(Station.__members__))]
    direction: Annotated[Direction, choices([d.value for d in Direction])] | None = None
    toward: Annotated[Borough, by_name(Borough), choices(list(Borough.__members__))] | None = None
    lines: list[Annotated[Line, by_name(Line), choices(list(Line.__members__))]] | None = None
    within_minutes: float | None = Field(default=None, allow_inf_nan=False)


class ArrivalReply(BaseModel):
    train: str
    toward: Borough | None
    destination: str
    eta: str


class SearchReply(BaseModel):
    arrivals: list[ArrivalReply]


# The route reads its own body, so FastAPI has to be told what goes in it.
SEARCH_DOCS = {
    "requestBody": {
        "required": True,
        "content": {
            "application/json": {
                "schema": SearchRequest.model_json_schema(),
                "example": {
                    "station": "QUEENSBORO_PLAZA",
                    "toward": "MANHATTAN",
                    "lines": ["N", "W"],
                    "within_minutes": 45,
                },
            }
        },
    }
}


def fail(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status)


def make_app(cache: TrainCache) -> FastAPI:
    app = FastAPI(title="Train server", redirect_slashes=False)

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException) -> JSONResponse:
        # POST /status is "no such thing" here, as in the other servers.
        status = 404 if request.url.path == "/status" else error.status_code
        return fail(status, str(error.detail))

    @app.post("/search-arrivals", openapi_extra=SEARCH_DOCS, responses={200: {"model": SearchReply}})
    async def search_arrivals(request: Request) -> Response:
        # The body is read by hand so that checking it is part of the timed lookup,
        # and a bad one gets 400 with {"error": ...}, not FastAPI's usual 422.
        body = bytearray()
        async for chunk in request.stream():
            if len(body) <= MAX_BODY:
                body += chunk
        if len(body) > MAX_BODY:
            return fail(400, f"send a JSON body of at most {MAX_BODY} bytes")
        if cache.stats is None:
            return fail(503, NOT_READY)

        start = time.perf_counter()
        try:
            query = SearchRequest.model_validate_json(bytes(body))
        except ValidationError as e:
            first = e.errors()[0]
            return fail(400, f"{'.'.join(map(str, first['loc'])) or 'body'}: {first['msg']}")
        found = cache.lookup(
            query.station,
            query.direction,
            toward=query.toward,
            lines=query.lines,
            within_minutes=query.within_minutes,
        )
        looked_up = time.perf_counter()
        reply = SearchReply(arrivals=[
            ArrivalReply(train=a.train, toward=a.toward, destination=a.destination, eta=a.eta.isoformat())
            for a in found
        ])
        data = reply.model_dump_json()
        lookup_ms = (looked_up - start) * 1000
        serialize_ms = (time.perf_counter() - looked_up) * 1000
        timing = f"lookup;dur={lookup_ms:.4f}, serialize;dur={serialize_ms:.4f}"
        return Response(data, media_type="application/json", headers={"Server-Timing": timing})

    @app.get("/status")
    async def status() -> JSONResponse:
        if cache.stats is None:
            return fail(503, NOT_READY)
        stats = asdict(cache.stats)
        stats["refreshed_at"] = cache.stats.refreshed_at.isoformat()
        return JSONResponse(
            {**stats, "next_refresh_in": cache.next_refresh_in, "refresh_seconds": cache.refresh_seconds}
        )

    return app
