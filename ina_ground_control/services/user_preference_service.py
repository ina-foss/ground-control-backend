"""
Service related to the persisted, per-user preferences.

Functions:
- get_user_preference
- get_project_sort_order
- set_project_sort_order

The preferences are individual: every function is keyed by the user's email and
never reads or writes a shared/global state. A user who never made a choice has
no row at all and transparently gets :data:`DEFAULT_PROJECT_SORT_ORDER`.
"""

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from ina_ground_control.constants.enums import ProjectSortOrder
from ina_ground_control.models.user_preference_model import UserPreference

# Default ordering of the projects listing for a user who never chose one.
# It matches the behaviour expected by the application (the most recently
# created project shows up first) and the documented fallback: created_at DESC.
DEFAULT_PROJECT_SORT_ORDER = ProjectSortOrder.NEWEST_FIRST


def get_user_preference(
    db: Session, user_email: Optional[str]
) -> Optional[UserPreference]:
    """
    Retrieve the stored preferences of a user.

    Parameters:
    db (Session): The database session used for querying.
    user_email (Optional[str]): The email of the user whose preferences are read;
        ``None`` (unauthenticated call) simply returns ``None``.

    Returns:
    Optional[UserPreference]: The row if the user already saved a preference,
        otherwise None.
    """
    if not user_email:
        return None
    return (
        db.query(UserPreference).filter(UserPreference.user_email == user_email).first()
    )


def get_project_sort_order(db: Session, user_email: Optional[str]) -> ProjectSortOrder:
    """
    Return the projects ordering selected by a user.

    Parameters:
    db (Session): The database session used for querying.
    user_email (Optional[str]): The email of the user whose preference is read.

    Returns:
    ProjectSortOrder: The persisted choice, or
        :data:`DEFAULT_PROJECT_SORT_ORDER` when the user never chose one.
    """
    preference = get_user_preference(db, user_email)
    if preference is None or preference.project_sort_order is None:
        return DEFAULT_PROJECT_SORT_ORDER
    return preference.project_sort_order


def set_project_sort_order(
    db: Session, user_email: str, sort_order: ProjectSortOrder
) -> UserPreference:
    """
    Persist the projects ordering chosen by a user (insert or update).

    The choice survives a logout/login since it is stored in the database and
    keyed by the user's email only.

    Parameters:
    db (Session): The database session used for querying.
    user_email (str): The email of the user making the choice.
    sort_order (ProjectSortOrder): The ordering to persist.

    Returns:
    UserPreference: The stored preferences row.
    """
    preference = get_user_preference(db, user_email)
    if preference is None:
        preference = UserPreference(
            user_email=user_email,
            project_sort_order=sort_order,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db.add(preference)
    else:
        preference.project_sort_order = sort_order
        preference.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)

    db.commit()
    db.refresh(preference)
    return preference
