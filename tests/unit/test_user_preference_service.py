"""Unit tests for the persisted, per-user projects ordering preference."""

# pylint: disable=redefined-outer-name
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

# See ``test_project_search`` for why ``task_schemas`` is imported first.
import ina_ground_control.schemas.task_schemas  # noqa: F401  pylint: disable=unused-import
from ina_ground_control.constants.enums import ProjectSortOrder
from ina_ground_control.models import Base
from ina_ground_control.models.user_model import User
from ina_ground_control.routers.projects import _resolve_sort_order
from ina_ground_control.services.user_preference_service import (
    DEFAULT_PROJECT_SORT_ORDER,
    get_project_sort_order,
    get_user_preference,
    set_project_sort_order,
)

USER_A = "user.a@example.com"
USER_B = "user.b@example.com"


@pytest.fixture()
def engine():
    """In-memory database shared by the successive "sessions" of a test."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture()
def session_factory(engine):
    """Factory opening a brand new session, i.e. simulating a new login."""
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = factory()
    session.add_all([User(email=USER_A), User(email=USER_B)])
    session.commit()
    session.close()
    return factory


def _request(email):
    """Minimal request carrying an authenticated user."""
    return SimpleNamespace(scope={"user": SimpleNamespace(email=email, roles=[])})


# --------------------------------------------------------------------------- #
# Default value                                                                #
# --------------------------------------------------------------------------- #
def test_user_without_preference_gets_the_documented_default(session_factory):
    session = session_factory()

    # No row at all for an existing user: nothing breaks, the default applies.
    assert get_user_preference(session, USER_A) is None
    assert get_project_sort_order(session, USER_A) == DEFAULT_PROJECT_SORT_ORDER
    assert DEFAULT_PROJECT_SORT_ORDER == ProjectSortOrder.NEWEST_FIRST

    session.close()


def test_unauthenticated_user_gets_the_default(session_factory):
    session = session_factory()

    assert get_project_sort_order(session, None) == DEFAULT_PROJECT_SORT_ORDER

    session.close()


# --------------------------------------------------------------------------- #
# G. Persistence across sessions (logout / login)                              #
# --------------------------------------------------------------------------- #
def test_choice_survives_logout_and_login(session_factory):
    # Session 1: the user selects A-Z.
    session = session_factory()
    set_project_sort_order(session, USER_A, ProjectSortOrder.TITLE_ASC)
    session.close()

    # Session 2 (new login): the choice is restored.
    session = session_factory()
    assert get_project_sort_order(session, USER_A) == ProjectSortOrder.TITLE_ASC
    session.close()


def test_preferences_are_individual(session_factory):
    session = session_factory()
    set_project_sort_order(session, USER_A, ProjectSortOrder.TITLE_ASC)
    set_project_sort_order(session, USER_B, ProjectSortOrder.NEWEST_FIRST)
    session.close()

    session = session_factory()
    # Each user keeps their own choice: nothing is shared/global.
    assert get_project_sort_order(session, USER_A) == ProjectSortOrder.TITLE_ASC
    assert get_project_sort_order(session, USER_B) == ProjectSortOrder.NEWEST_FIRST
    session.close()


def test_choice_can_be_updated_without_creating_a_second_row(session_factory):
    session = session_factory()
    set_project_sort_order(session, USER_A, ProjectSortOrder.TITLE_ASC)
    set_project_sort_order(session, USER_A, ProjectSortOrder.OLDEST_FIRST)
    session.close()

    session = session_factory()
    preference = get_user_preference(session, USER_A)
    assert preference is not None
    assert preference.project_sort_order == ProjectSortOrder.OLDEST_FIRST
    assert get_project_sort_order(session, USER_B) == DEFAULT_PROJECT_SORT_ORDER
    session.close()


# --------------------------------------------------------------------------- #
# Resolution used by the projects listing                                      #
# --------------------------------------------------------------------------- #
def test_explicit_sort_order_is_persisted_then_restored(session_factory):
    session = session_factory()

    # The user selects Z-A on the listing ...
    resolved = _resolve_sort_order(
        session, _request(USER_A), ProjectSortOrder.TITLE_DESC
    )
    assert resolved == ProjectSortOrder.TITLE_DESC
    session.close()

    # ... and a later refresh (no explicit choice) restores it.
    session = session_factory()
    assert (
        _resolve_sort_order(session, _request(USER_A), None)
        == ProjectSortOrder.TITLE_DESC
    )
    # Another user is not impacted.
    assert (
        _resolve_sort_order(session, _request(USER_B), None)
        == DEFAULT_PROJECT_SORT_ORDER
    )
    session.close()


def test_resolution_falls_back_to_the_default(session_factory):
    session = session_factory()

    assert (
        _resolve_sort_order(session, _request(USER_A), None)
        == DEFAULT_PROJECT_SORT_ORDER
    )
    # An unauthenticated request resolves too, without persisting anything.
    anonymous = SimpleNamespace(scope={})
    assert (
        _resolve_sort_order(session, anonymous, ProjectSortOrder.TITLE_ASC)
        == ProjectSortOrder.TITLE_ASC
    )
    assert get_user_preference(session, USER_A) is None

    session.close()
