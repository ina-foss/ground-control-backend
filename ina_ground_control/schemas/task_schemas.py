"""
Defines Data Transfer Object (DTO) classes for task-related data structures.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from ..constants.enums import Status, TaskDataType
from .annotation_schemas import AnnotationWithIdDto
from .task_comment_schemas import TaskCommentDto


class TaskBaseDto(BaseModel):
    """
    Base DTO for task objects.
    """

    name: str
    instruction: str | None = ""
    data_type: TaskDataType
    status: Status
    previous_status: Status | None = None
    lead_time: int | None
    step_id: int
    media_id: int
    documentation: str | None = ""
    expiration_date: datetime | None = None
    redundancy: int = 1
    priority: int = 0

    model_config = ConfigDict(from_attributes=True)


class TaskWithIdDto(TaskBaseDto):
    """
    Extends TaskBaseDto with an additional id field.
    """

    id: int
    created_at: datetime | None
    annotations: list[AnnotationWithIdDto] = []


class TaskCreateDto(TaskBaseDto):
    """
    DTO for creating new task instances.
    Includes all fields from TaskBaseDto plus an optional
     data field for additional task-specific data.
    """


class TaskListDto(TaskCreateDto):
    """
    DTO for listing tasks, extending TaskCreateDto with additional
     fields relevant for listing tasks.
    """

    id: int
    created_at: datetime | None
    updated_at: datetime | None
    task_comments: list[TaskCommentDto] = []
    step: StepProjectDto | None
    media: MediaDto | None
    annotations: list[AnnotationWithIdDto]

    model_config = ConfigDict(from_attributes=True)


class TaskListPerStep(TaskCreateDto):
    """
    DTO for listing tasks, extending TaskCreateDto with additional
     fields relevant for listing tasks.
    """

    id: int
    created_at: datetime | None
    updated_at: datetime | None
    task_comments: list[TaskCommentDto] = []
    annotations: list[AnnotationWithIdDto]

    model_config = ConfigDict(from_attributes=True)


from .media_schemas import MediaDto
from .step_schemas import StepProjectDto


class PaginatedTasksDTO(BaseModel):
    """
    DTO for handling paginated task request results.
    Contains a list of task requests and the total number of records available.
    """

    task_requests: list[TaskListDto]
    total_records: int


class ExpirationDateUpdateDto(BaseModel):
    expiration_date: datetime
