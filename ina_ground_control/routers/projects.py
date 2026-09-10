"""
This module contains the implementation of CRUD for managing projects within the application.
It provides FastAPI route handlers for creating, reading, updating, and deleting projects.
Projects are represented through DTOs (Data Transfer Objects) defined in `project_schemas.py`,
 and business logic is implemented in `project_service.py`.

Key Features:
    - Pagination support for listing projects.
    - Detailed project information retrieval by ID.
    - Creation of new projects with validation.
    - Update of existing projects with partial updates supported.
    - Deletion of projects by ID.

Dependencies:
    - Database session management via `get_db` from `src.database`.
    - Project-related schemas from `src.schemas.project_schemas`.
    - Business logic for project operations in `src.services.project_service`.
"""

import time
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi_keycloak_middleware import AuthorizationResult
from sqlalchemy.orm import Session

from ina_ground_control import get_db, logger
from ina_ground_control.constants.enums import (
    ProjectSearchField,
    ProjectSortOrder,
    SearchMode,
    Status,
)
from ina_ground_control.constants.roles import Permission
from ina_ground_control.exception.exceptions import ErrorCode, GroundControlException
from ina_ground_control.ina_user_admin.middleware import MatchStrategy
from ina_ground_control.ina_user_admin.middleware.auth_dependencies import (
    CheckPermissionsFromDB,
)
from ina_ground_control.models.project_model import Project
from ina_ground_control.schemas.project_schemas import (
    ProjectBaseDto,
    ProjectDetailDto,
    ProjectListDto,
    ProjectListDtoSummary,
    ProjectParametersResponse,
    ProjectUpdateDto,
    ProjectWithIdDto,
)
from ina_ground_control.services.project_service import (
    ProjectFilters,
    _get_relevant_tasks_for_projects,
    archive_project_service,
    create_project_crud,
    delete_project_crud,
    finish_project_service,
    get_progressed_tasks_count_for_project_service,
    get_project_by_id,
    get_project_by_id_based_on_user_role,
    get_project_parameters,
    get_projects_count,
    get_projects_summary,
    unarchive_project_service,
    update_project_crud,
)
from ina_ground_control.services.user_preference_service import (
    get_project_sort_order,
    set_project_sort_order,
)

router = APIRouter(tags=["project"])


def _current_user_email(request: Request) -> str | None:
    """Return the email of the authenticated user, or None when unauthenticated."""
    user = request.scope.get("user")
    return getattr(user, "email", None)


def _resolve_sort_order(
    db: Session, request: Request, sort_order: ProjectSortOrder | None
) -> ProjectSortOrder:
    """Resolve the ordering to apply and persist an explicit choice.

    Precedence: the ordering explicitly requested by the caller, else the one the
    user persisted previously, else the default (``created_at`` DESC, i.e. newest
    first). An explicit choice is stored for the current user only, so it is
    restored on the next call/session (and never shared between users).
    """
    user_email = _current_user_email(request)
    if sort_order is None:
        return get_project_sort_order(db, user_email)

    if user_email and get_project_sort_order(db, user_email) != sort_order:
        set_project_sort_order(db, user_email, sort_order)
    return sort_order


@router.get(
    "/projects/summary",
    response_model=list[ProjectListDtoSummary],
)
def read_projects_summary(
    response: Response,
    request: Request,
    search: str = Query(None, description="Text searched in the title or description"),
    search_mode: SearchMode = Query(
        SearchMode.EXACT,
        description="'exact' (SQL substring) or 'fuzzy' (typo/accent tolerant)",
    ),
    search_fields: list[ProjectSearchField] = Query(
        default_factory=lambda: [
            ProjectSearchField.TITLE,
            ProjectSearchField.DESCRIPTION,
        ],
        description=(
            "Restrict the text search to these project fields (title/description). "
            "Both are searched by default, the title being the priority field."
        ),
    ),
    min_score: float = Query(
        70.0, ge=0, le=100, description="Minimum similarity score for fuzzy search"
    ),
    projects_ids: list[int] = Query(
        None, description="Restrict to this set of project ids"
    ),
    # Named after the API contract (and consistent with the tasks listing); it
    # shadows the ``fastapi.status`` module imported for the other routes only.
    status: Status = Query(  # pylint: disable=redefined-outer-name
        None, description="Project status"
    ),
    created_by: str = Query(None, description="Email of the project's author"),
    is_published: bool = Query(None, description="Publication flag of the project"),
    tag_keys: list[str] = Query(
        None, description="Keep the projects carrying at least one of these tags"
    ),
    created_from: datetime = Query(
        None,
        description=(
            "Inclusive lower bound on the creation date. "
            "ISO 8601 format, e.g. 2026-06-07 or 2026-06-07T14:30:00"
        ),
        examples=["2026-06-07T00:00:00"],
    ),
    created_to: datetime = Query(
        None,
        description=(
            "Inclusive upper bound on the creation date. "
            "ISO 8601 format, e.g. 2026-06-07 or 2026-06-07T14:30:00"
        ),
        examples=["2026-06-07T23:59:59"],
    ),
    updated_from: datetime = Query(
        None,
        description=(
            "Inclusive lower bound on the update date. "
            "ISO 8601 format, e.g. 2026-06-07 or 2026-06-07T14:30:00"
        ),
        examples=["2026-06-07T00:00:00"],
    ),
    updated_to: datetime = Query(
        None,
        description=(
            "Inclusive upper bound on the update date. "
            "ISO 8601 format, e.g. 2026-06-07 or 2026-06-07T14:30:00"
        ),
        examples=["2026-06-07T23:59:59"],
    ),
    sort_order: ProjectSortOrder = Query(
        None,
        description=(
            "Ordering of the whole listing, applied before the pagination. "
            "Omitted, the ordering the user selected last is restored (or "
            "'newest_first' by default); provided, it becomes the user's new "
            "persisted choice."
        ),
    ),
    skip: int = 0,
    limit: int = 100,
    db: Session = Depends(get_db),
) -> list[ProjectListDtoSummary]:
    """Retrieve a list of projects with cumulative filters, sorting and pagination.

    Every filter is cumulative (``AND``) and applied by the database, which then
    sorts the whole result set before the ``skip``/``limit`` pagination is
    applied, so a page always reflects the global ranking. The total number of
    matching projects is exposed through the ``X-Total-Count`` response header.
    """
    start_total = time.perf_counter()

    fields = [field.value for field in search_fields] if search_fields else None
    filters = ProjectFilters(
        search=search,
        search_mode=search_mode,
        search_fields=fields,
        min_score=min_score,
        project_ids=projects_ids,
        status=status,
        created_by=created_by,
        is_published=is_published,
        tag_keys=tag_keys,
        created_from=created_from,
        created_to=created_to,
        updated_from=updated_from,
        updated_to=updated_to,
    )
    effective_sort_order = _resolve_sort_order(db, request, sort_order)

    # Get total count efficiently with a single COUNT query
    start = time.perf_counter()
    total_count = get_projects_count(db, filters=filters)
    logger.info("get_projects_count took %.3fs", time.perf_counter() - start)

    # Get paginated projects with optimized query
    start = time.perf_counter()
    summaries = get_projects_summary(
        db,
        request,
        skip=skip,
        limit=limit,
        filters=filters,
        sort_order=effective_sort_order,
    )
    logger.info("get_projects_summary took %.3fs", time.perf_counter() - start)

    response.headers["X-Total-Count"] = str(total_count)

    start = time.perf_counter()
    result = [ProjectListDtoSummary(**summary) for summary in summaries]
    logger.info("Building response took %.3fs", time.perf_counter() - start)
    logger.info(
        "Total read_projects_summary took %.3fs", time.perf_counter() - start_total
    )

    return result


@router.post("/project", response_model=ProjectDetailDto)
def create_project(
    project: ProjectBaseDto,
    db: Session = Depends(get_db),
    _authorization_result: AuthorizationResult = Depends(
        CheckPermissionsFromDB([Permission.CREATE_PROJECT.value], MatchStrategy.AND)
    ),
    # pylint: disable=invalid-name
) -> ProjectDetailDto:
    """Create a new project."""
    try:
        return create_project_crud(db, project)
    except Exception as e:
        logger.error("Failed to create project: %s", e)
        raise GroundControlException(
            ErrorCode.GENERIC_CLIENT_ERROR, details="Failed to create project"
        ) from e


@router.get(
    "/project/{project_id}/basic",
    response_model=ProjectListDto,
    response_model_by_alias=False,
)
def read_project_basic(project_id: int, db: Session = Depends(get_db)) -> Project:
    """Get a project without user-based filtering."""
    project = get_project_by_id(db, project_id=project_id)
    return project


@router.get(
    "/project/{project_id}",
    response_model=ProjectListDto,
    response_model_by_alias=False,
)
def read_project(
    project_id: int, request: Request, db: Session = Depends(get_db)
) -> Project:
    """Get a project filtered according to the user's role."""
    project = get_project_by_id_based_on_user_role(db, request, project_id=project_id)
    return project


@router.put("/project/{project_id}", response_model=ProjectWithIdDto)
def update_project(
    project_id: int,
    request: Request,
    project: ProjectUpdateDto,
    db: Session = Depends(get_db),
    _authorization_result: AuthorizationResult = Depends(
        CheckPermissionsFromDB([Permission.UPDATE_PROJECT.value], MatchStrategy.AND)
    ),
    # pylint: disable=invalid-name
) -> Project:
    """Update an existing project by ID."""
    user = request.scope.get("user", {})
    email = user.email
    updated_project = update_project_crud(db, project, project_id, email)
    if updated_project is None:
        logger.error("Failed to update project with id: %d", project_id)
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND, resource="Project", id=project_id
        )
    return updated_project


@router.delete(
    "/project/{project_id}",
    status_code=status.HTTP_200_OK,
    response_model=ProjectWithIdDto,
)
def delete_project(
    project_id: int,
    db: Session = Depends(get_db),
    _authorization_result: AuthorizationResult = Depends(
        CheckPermissionsFromDB([Permission.DELETE_PROJECT.value], MatchStrategy.AND)
    ),
    # pylint: disable=invalid-name
):
    """Delete a project by ID."""
    deleted_project = delete_project_crud(db, project_id)
    if deleted_project is None:
        logger.error("Failed to delete project with id: %d", project_id)
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND, resource="Project", id=project_id
        )
    return deleted_project


@router.get("/{project_id}/parameters", response_model=ProjectParametersResponse)
def read_project_parameters(project_id: int, db: Session = Depends(get_db)):
    parameters = get_project_parameters(db, project_id)
    if parameters is None:
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND, resource="Project", id=project_id
        )
    return parameters


@router.post("/{project_id}/finish", response_model=ProjectWithIdDto)
def finish_project(
    project_id: int,
    db: Session = Depends(get_db),
    _authorization_result: AuthorizationResult = Depends(
        CheckPermissionsFromDB([Permission.FINISH_PROJECT.value], MatchStrategy.AND)
    ),
    # pylint: disable=invalid-name):
):
    project = finish_project_service(db, project_id)
    return project


@router.post("/{project_id}/progressed_tasks/count", response_model=int)
def get_progressed_tasks_count_for_project(
    project_id: int, db: Session = Depends(get_db)
):
    return get_progressed_tasks_count_for_project_service(db, project_id)


@router.post("/{project_id}/archive", response_model=ProjectWithIdDto)
def archive_project(
    project_id: int,
    db: Session = Depends(get_db),
    _authorization_result: AuthorizationResult = Depends(
        CheckPermissionsFromDB([Permission.ARCHIVE_PROJECT.value], MatchStrategy.AND)
    ),
    # pylint: disable=invalid-name):
):
    project = archive_project_service(db, project_id)
    return project


@router.post("/{project_id}/unarchive", response_model=ProjectWithIdDto)
def unarchive_project(
    project_id: int,
    db: Session = Depends(get_db),
    _authorization_result: AuthorizationResult = Depends(
        CheckPermissionsFromDB([Permission.UNARCHIVE_PROJECT.value], MatchStrategy.AND)
    ),
    # pylint: disable=invalid-name):
):
    project = unarchive_project_service(db, project_id)
    return project


@router.get("/project/{project_id}/relevant-task")
def get_relevant_task_for_project(
    project_id: int,
    request: Request,
    user_email: str = Query(None, description="user_email"),
    db: Session = Depends(get_db),
):
    """
    Get relevant tasks for a project:
    - Admin / debug can pass user_email explicitly
    - Otherwise uses authenticated user from token
    """

    user = request.scope.get("user", {})
    email = user.email
    final_email = user_email if user_email else email

    result = _get_relevant_tasks_for_projects(
        db=db,
        project_ids=[project_id],
        user_email=final_email,
    )

    return {
        "project_id": project_id,
        "task_ids": result.get(project_id, []),
    }
