"""
Defines Data Transfer Object (DTO) classes for user-related data structures.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict

from ina_ground_control.constants.enums import ProjectSortOrder
from ina_ground_control.ina_user_admin.schemas.user import UserInfoResponse

from .annotation_schemas import AnnotationCreate
from .project_schemas import ProjectDetailDto
from .task_schemas import TaskListDto


class UserDto(UserInfoResponse):
    """
    DTO representing a user object, extending UserBaseDto with associated projects.
    """

    projects: list[ProjectDetailDto] = []
    annotations: list[AnnotationCreate] = []
    created_at: Optional[datetime]

    model_config = ConfigDict(from_attributes=True)


class UserWithTasksDto(UserDto):
    """
    DTO representing a user object with associated tasks.
    """

    tasks: list[TaskListDto] = []


class UserPreferenceUpdateDto(BaseModel):
    """
    DTO used to update the preferences of the authenticated user.
    """

    project_sort_order: ProjectSortOrder


class UserPreferenceDto(BaseModel):
    """
    DTO exposing the preferences of the authenticated user.

    A user who never chose anything gets the documented defaults
    (``project_sort_order`` = ``newest_first``).
    """

    user_email: str
    project_sort_order: ProjectSortOrder

    model_config = ConfigDict(from_attributes=True)
