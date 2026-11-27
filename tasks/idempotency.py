import copy
import json
from typing import Any
from rest_framework.response import Response
from .errors import error_response

# Module-level store: {key: {"body": normalized_body, "status_code": int, "data": Any}}
IDEMPOTENCY_STORE: dict[str, dict[str, Any]] = {}


def _canonical_body(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, default=str)


def check_idempotency(request) -> Response | None:
    """Return a cached or 422 Response if Idempotency-Key matches an entry."""
    key = request.headers.get("Idempotency-Key")
    if not key:
        return None

    record = IDEMPOTENCY_STORE.get(key)
    if record is None:
        return None

    current_body = _canonical_body(request.data)
    if record["body"] != current_body:
        return error_response(
            code="IDEMPOTENCY_CONFLICT",
            message="Idempotency-Key reuse with a different request body",
            details=[
                {
                    "field": "Idempotency-Key",
                    "issue": "key was already used with a different payload",
                }
            ],
            status_code=422,
        )

    return Response(copy.deepcopy(record["data"]), status=record["status_code"])


def store_idempotent_response(request, response: Response) -> None:
    """Store only successful (2xx) responses for Idempotency-Key."""
    key = request.headers.get("Idempotency-Key")
    if not key:
        return

    if 200 <= response.status_code < 300:
        IDEMPOTENCY_STORE[key] = {
            "body": _canonical_body(request.data),
            "status_code": response.status_code,
            "data": copy.deepcopy(response.data),
        }