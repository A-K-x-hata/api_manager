from django.db import transaction
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.response import Response

from .ai import ParserConfigurationError, break_down_task, parse_task_text
from .errors import error_response, format_serializer_errors
from .idempotency import check_idempotency, store_idempotent_response
from .models import Task
from .serializers import SubtaskSerializer, TaskSerializer


class TaskViewSet(viewsets.ModelViewSet):
    queryset = Task.objects.prefetch_related("subtasks").order_by("-created_at")
    serializer_class = TaskSerializer
    filter_backends = [DjangoFilterBackend, SearchFilter, OrderingFilter]
    filterset_fields = ["priority", "completed", "parent"]
    search_fields = ["title", "description"]
    ordering_fields = ["created_at", "updated_at", "due_date", "priority"]

    def _get_task_or_error(self, pk: str) -> tuple[Task | None, Response | None]:
        try:
            task = Task.objects.prefetch_related("subtasks").get(pk=pk)
            return task, None
        except (Task.DoesNotExist, ValueError, TypeError):
            return None, error_response(
                code="NOT_FOUND",
                message="Task not found",
                details=[{"field": "id", "issue": f"Task with id '{pk}' does not exist"}],
                status_code=404,
            )

    def retrieve(self, request, pk=None):
        task, err = self._get_task_or_error(pk)
        if err:
            return err
        serializer = self.get_serializer(task)
        return Response(serializer.data, status=status.HTTP_200_OK)

    def create(self, request):
        cached = check_idempotency(request)
        if cached is not None:
            return cached

        serializer = self.get_serializer(data=request.data)
        if not serializer.is_valid():
            return error_response(
                code="VALIDATION_ERROR",
                message="Validation failed",
                details=format_serializer_errors(serializer.errors),
                status_code=400,
            )

        serializer.save()
        resp = Response(serializer.data, status=status.HTTP_201_CREATED)
        store_idempotent_response(request, resp)
        return resp

    def update(self, request, pk=None, partial: bool = False):
        task, err = self._get_task_or_error(pk)
        if err:
            return err

        serializer = self.get_serializer(task, data=request.data, partial=partial)
        if not serializer.is_valid():
            return error_response(
                code="VALIDATION_ERROR",
                message="Validation failed",
                details=format_serializer_errors(serializer.errors),
                status_code=400,
            )

        serializer.save()
        return Response(serializer.data, status=status.HTTP_200_OK)

    def partial_update(self, request, pk=None):
        return self.update(request, pk=pk, partial=True)

    def destroy(self, request, pk=None):
        task, err = self._get_task_or_error(pk)
        if err:
            return err
        task.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["post"], url_path="from-text")
    def create_from_text(self, request):
        cached = check_idempotency(request)
        if cached is not None:
            return cached

        text = request.data.get("text") if isinstance(request.data, dict) else None
        if not isinstance(text, str) or not text.strip():
            return error_response(
                code="VALIDATION_ERROR",
                message="Validation failed",
                details=[{"field": "text", "issue": "must be a non-empty string"}],
                status_code=400,
            )

        backend = request.data.get("backend", "rules")
        try:
            parsed_data = parse_task_text(text=text, backend=backend)
        except ParserConfigurationError as exc:
            return error_response(
                code="SERVICE_UNAVAILABLE",
                message="Parser backend configuration missing",
                details=[{"field": "LLM_API_KEY", "issue": str(exc)}],
                status_code=503,
            )
        except Exception as exc:
            return error_response(
                code="UPSTREAM_PARSE_ERROR",
                message="Failed to parse task text",
                details=[{"field": "text", "issue": str(exc)}],
                status_code=502,
            )

        serializer = self.get_serializer(data=parsed_data)
        if not serializer.is_valid():
            return error_response(
                code="UPSTREAM_VALIDATION_ERROR",
                message="Parsed task data failed validation",
                details=format_serializer_errors(serializer.errors),
                status_code=502,
            )

        serializer.save()
        resp = Response(serializer.data, status=status.HTTP_201_CREATED)
        store_idempotent_response(request, resp)
        return resp

    @action(detail=True, methods=["get", "post"], url_path="subtasks")
    def subtasks(self, request, pk=None):
        parent_task, err = self._get_task_or_error(pk)
        if err:
            return err

        if request.method == "GET":
            children = parent_task.subtasks.order_by("created_at")
            serializer = SubtaskSerializer(children, many=True)
            return Response(serializer.data, status=status.HTTP_200_OK)

        if parent_task.parent_id is not None:
            return error_response(
                code="INVALID_SUBTASK_OPERATION",
                message="A task that is itself a subtask cannot be given subtasks",
                details=[{"field": "parent", "issue": "subtasks cannot have subtasks"}],
                status_code=400,
            )

        payload = dict(request.data) if isinstance(request.data, dict) else {}
        payload["parent"] = parent_task.id
        if "description" not in payload or not str(payload.get("description", "")).strip():
            payload["description"] = f"Subtask under {parent_task.title}"

        serializer = TaskSerializer(data=payload)
        if not serializer.is_valid():
            return error_response(
                code="VALIDATION_ERROR",
                message="Validation failed",
                details=format_serializer_errors(serializer.errors),
                status_code=400,
            )

        serializer.save()
        return Response(serializer.data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=["post"], url_path="breakdown")
    def breakdown(self, request, pk=None):
        cached = check_idempotency(request)
        if cached is not None:
            return cached

        parent_task, err = self._get_task_or_error(pk)
        if err:
            return err

        if parent_task.parent_id is not None:
            return error_response(
                code="INVALID_BREAKDOWN_OPERATION",
                message="A task that is itself a subtask cannot be broken down",
                details=[{"field": "parent", "issue": "subtasks cannot be broken down"}],
                status_code=400,
            )

        raw_subtasks = break_down_task(parent_task)
        prepared_items = [
            {**item, "parent": parent_task.id} for item in raw_subtasks
        ]

        serializer = TaskSerializer(data=prepared_items, many=True)
        if not serializer.is_valid():
            return error_response(
                code="VALIDATION_ERROR",
                message="Subtask breakdown validation failed",
                details=format_serializer_errors(serializer.errors),
                status_code=400,
            )

        with transaction.atomic():
            created_subtasks = serializer.save()

        response_data = SubtaskSerializer(created_subtasks, many=True).data
        resp = Response(response_data, status=status.HTTP_201_CREATED)
        store_idempotent_response(request, resp)
        return resp