from datetime import date, timedelta
import re
from typing import Any
from .models import Task


class ParserConfigurationError(Exception):
    """Raised when an optional external parser backend is misconfigured."""


def _next_monthly_first(ref_date: date) -> date:
    """Return the next occurrence of the 1st of a month on or after ref_date."""
    if ref_date.day == 1:
        return ref_date
    if ref_date.month == 12:
        return date(ref_date.year + 1, 1, 1)
    return date(ref_date.year, ref_date.month + 1, 1)


def parse_task_text(
    text: str,
    today: date | None = None,
    backend: str = "rules",
) -> dict[str, Any]:
    """Parse natural-language task text into structured fields.

    Signature for future LLM swap:
        parse_task_text(text: str, today: date | None = None, backend: str = "rules") -> dict[str, Any]
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Input text must be a non-empty string.")

    if backend == "llm":
        from django.conf import settings
        if not getattr(settings, "LLM_API_KEY", None):
            raise ParserConfigurationError("LLM_API_KEY is not configured.")
        raise NotImplementedError("LLM backend integration is not implemented yet.")

    if backend != "rules":
        raise ValueError(f"Unsupported parser backend: {backend}")

    ref_date = today or date.today()
    cleaned = " ".join(text.strip().split())
    lowered = cleaned.lower()

    # Priority detection
    priority = "medium"
    if re.search(r"\b(urgent|asap|critical|high priority|high)\b", lowered):
        priority = "high"
    elif re.search(r"\b(low priority|whenever|someday|low)\b", lowered):
        priority = "low"

    # Recurrence & due date detection
    recurrence: str | None = None
    due_date: str | None = None

    has_every_month = bool(re.search(r"\bevery month\b", lowered))
    has_first = bool(re.search(r"\b1st\b", lowered))

    if has_every_month or has_first:
        recurrence = "monthly"
        due_date = _next_monthly_first(ref_date).isoformat()
    elif re.search(r"\btomorrow\b", lowered):
        due_date = (ref_date + timedelta(days=1)).isoformat()
    elif re.search(r"\btoday\b", lowered):
        due_date = ref_date.isoformat()

    # Clean leading prefixes for title
    title = re.sub(
        r"^(remind me to|please remind me to|i need to|need to|create a task to|task:)\s+",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()

    # Strip trailing schedule phrases from title if present
    title = re.sub(
        r"\s+(on the 1st of every month|every month|tomorrow|today|high priority|low priority)$",
        "",
        title,
        flags=re.IGNORECASE,
    ).strip()

    return {
        "title": title or cleaned,
        "description": cleaned,
        "priority": priority,
        "due_date": due_date,
        "recurrence": recurrence,
    }


def break_down_task(task: Task) -> list[dict[str, Any]]:
    """Break a parent Task into a list of subtask dictionaries."""
    source_text = (task.title or "").strip()

    # Split on ' and ' or commas when multiple clauses are present
    parts = [
        segment.strip(" .,-")
        for segment in re.split(r"\s+and\s+|,\s*", source_text, flags=re.IGNORECASE)
        if segment.strip(" .,-")
    ]

    if len(parts) >= 2:
        items = parts
    else:
        # Fallback rule-based templates for a single-clause task
        items = [
            f"Plan and prepare for: {source_text}",
            f"Execute main steps for: {source_text}",
            f"Review and verify completion of: {source_text}",
        ]

    return [
        {
            "title": item[:255],
            "description": f"Subtask for: {source_text}",
            "priority": task.priority,
            "due_date": task.due_date.isoformat() if task.due_date else None,
            "completed": False,
        }
        for item in items
    ]