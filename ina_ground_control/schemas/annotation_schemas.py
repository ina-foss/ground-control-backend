"""
Defines Data Transfer Object (DTO) classes for annotation-related data structures.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from ina_ground_control.constants.enums import Status
from ina_ground_control.schemas.annotation_task_association import AnnotationTaskCreate


class AnnotationBase(BaseModel):
    """
    DTO containing all basic informations about Task except result
    """

    user_email: str
    annotation_status: Status
    version: int


class AnnotationWithIdDto(AnnotationBase):
    """
    DTO base infos + its ID
    """

    id: int
    created_at: datetime | None
    skipped_by: str | None


class AnnotationCreate(AnnotationBase):
    """
    DTO to create an annotation object
    """

    result: dict[str, Any] | None


class AnnotationFullCreate(BaseModel):
    annotation: AnnotationCreate
    association: AnnotationTaskCreate


class AnnotationDto(AnnotationCreate):
    """
    DTO representing an annotation object, including association with task and project.
    """

    id: int
    created_at: datetime | None
    updated_at: datetime | None
    validated_at: datetime | None

    model_config = ConfigDict(from_attributes=True)


class AnnotationStatusUpdate(BaseModel):
    """
    DTO to change the status of an annotation.

    Only the statuses an annotator can toggle between are accepted.
    """

    status: Literal[Status.IN_PROGRESS, Status.DONE]
