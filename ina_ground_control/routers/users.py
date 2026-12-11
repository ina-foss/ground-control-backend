"""
This module defines the API endpoints related to user management within the application.
It includes routes for retrieving user data, utilizing the Keycloak middleware for
authentication and permission checks.
"""

from fastapi import APIRouter, Depends, Request, status
from pydantic import EmailStr
from sqlalchemy.orm import Session

from ina_ground_control import get_db, logger
from ina_ground_control.constants.roles import Permission
from ina_ground_control.exception.exceptions import ErrorCode, GroundControlException
from ina_ground_control.schemas.user_schemas import (
    UserPreferenceDto,
    UserPreferenceUpdateDto,
)
from ina_ground_control.services.user_preference_service import (
    get_project_sort_order,
    set_project_sort_order,
)
from ina_ground_control.services.user_service import get_user_by_email_crud

router = APIRouter(tags=["user"])


def _authenticated_email(request: Request) -> str:
    """Return the email of the authenticated user or raise a 404-like error."""
    user = request.scope.get("user")
    email = getattr(user, "email", None)
    if not email:
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND, resource="User", id="current"
        )
    return email


@router.get("/user/")
def get_user_by_email(email: EmailStr, db: Session = Depends(get_db)):
    try:
        user = get_user_by_email_crud(db, email)
        if user is not None:
            return status.HTTP_200_OK
    except Exception as e:
        logger.error("Failed to retrieve user: %s", e)
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND, resource="User", id=email
        ) from e


@router.get("/user/roles", response_model=Permission)
def get_all_roles():
    roles = Permission.CREATE_TASK_COMMENT
    return roles


@router.get("/user/preferences", response_model=UserPreferenceDto)
def read_user_preferences(request: Request, db: Session = Depends(get_db)):
    """Return the preferences of the authenticated user.

    The preferences are strictly individual. A user who never saved any choice
    gets the defaults, so the endpoint never fails for an existing user.
    """
    email = _authenticated_email(request)
    return UserPreferenceDto(
        user_email=email,
        project_sort_order=get_project_sort_order(db, email),
    )


@router.put("/user/preferences", response_model=UserPreferenceDto)
def update_user_preferences(
    preferences: UserPreferenceUpdateDto,
    request: Request,
    db: Session = Depends(get_db),
):
    """Persist the preferences of the authenticated user.

    The choice is stored per user (keyed by email), so it is restored after a
    logout/login and never leaks to another user.
    """
    email = _authenticated_email(request)
    preference = set_project_sort_order(db, email, preferences.project_sort_order)
    return UserPreferenceDto.model_validate(preference)
