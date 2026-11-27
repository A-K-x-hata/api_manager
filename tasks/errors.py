from typing import Any
from rest_framework.response import Response


def error_response(
    code: str,
    message: str,
    details: list[dict[str, str]] | None = None,
    status_code: int = 400,
) -> Response:
    """Return a standardized error response envelope."""
    payload = {
        "error": {
            "code": str(code),
            "message": str(message),
            "details": details if details is not None else [],
        }
    }
    return Response(payload, status=status_code)


def format_serializer_errors(errors: Any) -> list[dict[str, str]]:
    """Convert DRF serializer.errors into [{'field': ..., 'issue': ...}]."""
    formatted: list[dict[str, str]] = []

    if isinstance(errors, list):
        for item in errors:
            if isinstance(item, dict):
                formatted.extend(format_serializer_errors(item))
            else:
                formatted.append({"field": "non_field_errors", "issue": str(item)})
        return formatted

    if isinstance(errors, dict):
        for field, messages in errors.items():
            field_name = str(field)
            if isinstance(messages, list):
                for msg in messages:
                    if isinstance(msg, (dict, list)):
                        formatted.extend(format_serializer_errors({field_name: msg}))
                    else:
                        formatted.append({"field": field_name, "issue": str(msg)})
            elif isinstance(messages, dict):
                nested = format_serializer_errors(messages)
                for entry in nested:
                    formatted.append(
                        {
                            "field": f"{field_name}.{entry['field']}",
                            "issue": entry["issue"],
                        }
                    )
            else:
                formatted.append({"field": field_name, "issue": str(messages)})
        return formatted

    formatted.append({"field": "non_field_errors", "issue": str(errors)})
    return formatted