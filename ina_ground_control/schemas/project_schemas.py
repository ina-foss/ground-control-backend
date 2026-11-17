"""
Defines Data Transfer Object (DTO) classes for project-related data structures.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from ina_ground_control.constants.enums import Status
from ina_ground_control.schemas.media_schemas import MediaCreate
from ina_ground_control.schemas.step_schemas import StepDetailDto, StepDto
from ina_ground_control.schemas.task_schemas import TaskWithIdDto


class ProjectBaseDto(BaseModel):
    """
    Base DTO for project objects.
    """

    title: str | None
    description: str | None
    status: Status | None
    is_published: bool | None
    empty_annotations: bool | None
    allow_skip: bool | None
    control_weights: int | None
    pinned_at: datetime | None
    created_by: str
    updated_at: datetime | None = None
    updated_by: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ProjectWithIdDto(ProjectBaseDto):
    """
    Extends ProjectBaseDto with an additional id field.
    """

    id: int


class ProjectDetailDto(ProjectWithIdDto):
    """
    Detailed DTO for project objects, including creation and update timestamps,
    a list of tasks, and counts of users with annotations and total tasks.

    Used in `/dashboard` view
    """

    created_at: datetime | None
    updated_at: datetime | None
    steps: list[StepDto]
    medias: list[MediaCreate]


class ProjectListDto(ProjectWithIdDto):
    """
    DTO for listing projects, including a list of tasks.

    Used in `/{project_id}` view
    """

    created_at: datetime | None
    updated_at: datetime | None
    medias: list[MediaCreate]
    # GC_ADMIN sees full steps and tasks
    steps: list[StepDetailDto] | None = []
    # Non-admin users get a "single task" [0]
    tasks_to_annotate: list[TaskWithIdDto] | None = None


class ProjectListDtoSummary(BaseModel):
    id: int
    created_by: str
    title: str
    description: str | None
    steps_count: int
    status: Status | None
    created_at: datetime | None = None
    tasks_id_to_annotate: list[int] | None = None


class ProjectParametersResponse(BaseModel):
    redundancy: int
    completeness_rate: float
    allow_empty_annotation: bool
    max_tasks_per_person: int
    allow_skip: bool


class ProjectUpdateDto(BaseModel):
    """
    DTO used to update a project's title and description only.
    """

    title: str | None = None
    description: str | None = None
