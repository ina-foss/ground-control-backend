"""
Define the SQLModel model holding the per-user UI preferences.

A preference is strictly individual: the row is keyed by the user's email, so
two users never share the same preference row. Users without a row simply fall
back to the documented defaults (see ``user_preference_service``), which keeps
every already-existing user working after the migration.

Classes:
    UserPreference (SQLModel): SQLModel model representing a user's preferences.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import Column, DateTime, Enum, ForeignKey, String, func
from sqlmodel import Field, SQLModel

from ina_ground_control.constants.enums import ProjectSortOrder


class UserPreference(SQLModel, table=True):
    """
    Represents the persisted preferences of a single user.

    Attributes:
        user_email (str): The user owning the preferences (Primary Key, FK to user.email).
        project_sort_order (ProjectSortOrder): The ordering the user selected for
            the projects listing.
        created_at (datetime): When the preferences row was created.
        updated_at (datetime): When the preferences row was last updated.
    """

    __tablename__ = "user_preference"

    user_email: str = Field(
        sa_column=Column(String(255), ForeignKey("user.email"), primary_key=True)
    )
    project_sort_order: ProjectSortOrder = Field(
        default=ProjectSortOrder.NEWEST_FIRST,
        sa_column=Column(
            Enum(ProjectSortOrder),
            nullable=False,
            default=ProjectSortOrder.NEWEST_FIRST,
            server_default=ProjectSortOrder.NEWEST_FIRST.name,
        ),
    )
    created_at: datetime = Field(
        sa_column=Column(DateTime, default=func.now(), nullable=False)
    )
    updated_at: Optional[datetime] = Field(
        default=None,
        sa_column=Column(DateTime, default=func.now(), onupdate=func.now()),
    )
