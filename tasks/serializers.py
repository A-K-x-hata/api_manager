from datetime import date as dt_date
import re
from rest_framework import serializers
from .models import Task


class SubtaskSerializer(serializers.ModelSerializer):
    class Meta:
        model = Task
        fields = [
            "id",
            "title",
            "description",
            "priority",
            "due_date",
            "completed",
            "recurrence",
            "parent",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class TaskSerializer(serializers.ModelSerializer):
    subtasks = SubtaskSerializer(many=True, read_only=True)
    subtasks_input = SubtaskSerializer(many=True, write_only=True, required=False)
    completed = serializers.BooleanField(required=False)
    due_date = serializers.CharField(required=False, allow_null=True)

    class Meta:
        model = Task
        fields = [
            "id",
            "title",
            "description",
            "priority",
            "due_date",
            "completed",
            "recurrence",
            "parent",
            "subtasks",
            "subtasks_input",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def validate_title(self, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise serializers.ValidationError("must not be empty")
        return value.strip()

    def validate_description(self, value: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise serializers.ValidationError("must not be empty")
        return value.strip()

    def validate_completed(self, value: object) -> bool:
        if not isinstance(value, bool):
            raise serializers.ValidationError("must be a boolean")
        return value

    def validate_priority(self, value: str) -> str:
        allowed = {"low", "medium", "high"}
        if value not in allowed:
            raise serializers.ValidationError("must be one of low, medium, high")
        return value

    def validate_due_date(self, value: str | None) -> dt_date | None:
        if value is None or value == "":
            return None
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise serializers.ValidationError("must be a real YYYY-MM-DD date")
        try:
            year_s, month_s, day_s = value.split("-")
            return dt_date(int(year_s), int(month_s), int(day_s))
        except ValueError as exc:
            raise serializers.ValidationError("must be a real YYYY-MM-DD date") from exc

    def validate_parent(self, parent_task: Task | None) -> Task | None:
        if parent_task is None:
            return None
        if self.instance and parent_task.id == self.instance.id:
            raise serializers.ValidationError("a task cannot be its own parent")
        if parent_task.parent_id is not None:
            raise serializers.ValidationError("a subtask cannot be used as a parent")
        return parent_task

    def create(self, validated_data: dict) -> Task:
        subtasks_data = validated_data.pop("subtasks_input", [])
        parent_task = Task.objects.create(**validated_data)

        for subtask_item in subtasks_data:
            child_data = dict(subtask_item)
            child_data.pop("parent", None)
            child_data.pop("subtasks_input", None)
            Task.objects.create(parent=parent_task, **child_data)

        return parent_task