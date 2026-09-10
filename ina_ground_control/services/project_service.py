"""
Service related to project objects.

Functions:
- get_projects
- get_project_by_id
- create_project_crud
- update_project_crud
- delete_project_crud

Classes:
- ProjectFilters: the cumulative criteria of a projects listing.
- ProjectSearchService: text search, filters, sorting and pagination of the
  projects, following the same philosophy as the tasks listing of a step
  (``read_step_tasks`` / ``task_service``):

    * every structural filter is expressed in SQL and the clauses are
      **cumulative** (``AND``), shared between the ``COUNT`` query and the
      paginated one so both always stay consistent;
    * the ``exact`` text search becomes an ``ILIKE`` clause, the ``fuzzy`` one is
      delegated to the shared ``FuzzySearchEngine`` of ``utils.fuzzy_search``;
    * the ordering is applied by the database **before** ``LIMIT``/``OFFSET``, so
      a page always reflects the ranking of the whole dataset, never a
      re-ordering of a single page.
"""

import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, List, Optional

from fastapi import Request
from sqlalchemy import and_, asc, case, func, or_, select
from sqlalchemy.orm import Session, joinedload, selectinload

from ina_ground_control import logger
from ina_ground_control.constants.enums import ProjectSortOrder, SearchMode, Status
from ina_ground_control.constants.roles import Permission
from ina_ground_control.exception.exceptions import ErrorCode, GroundControlException
from ina_ground_control.models.annotation_model import Annotation
from ina_ground_control.models.annotation_task_association import (
    AnnotationTask,
    InOutEnum,
)
from ina_ground_control.models.project_model import Project
from ina_ground_control.models.step_model import Step
from ina_ground_control.models.tag_project_association import TagProject
from ina_ground_control.models.task_model import Task
from ina_ground_control.schemas.project_schemas import ProjectBaseDto, ProjectUpdateDto
from ina_ground_control.utils.fuzzy_search import FuzzySearchEngine

# Public search field name -> searched column. ``name`` is the public name of
# the project title, which is what the UI displays and sorts on.
PROJECT_SEARCH_COLUMNS = {
    "name": Project.title,
    "description": Project.description,
}

# Public search field name -> model/row attribute used by the fuzzy engine.
_PROJECT_SEARCH_ATTRIBUTES = {
    "name": "title",
    "description": "description",
}

# Ranking weights of the fuzzy engine, keyed by row attribute. The name/title is
# the priority field: a description match must be clearly better to be ranked
# above a name match.
_PROJECT_FIELD_WEIGHTS = {"title": 1.0, "description": 0.85}

# Default fields of the text search: name first, then description.
DEFAULT_PROJECT_SEARCH_FIELDS = ("name", "description")

# Ordering clauses per sort mode. Each mode ends with the primary key so the
# ordering is total (deterministic and stable across refreshes) even when two
# projects share the same creation date or the same name. ``lower(title)`` makes
# the alphabetical order case-insensitive and identical on every backend.
_ORDER_BY_CLAUSES = {
    ProjectSortOrder.NEWEST_FIRST: (Project.created_at.desc(), Project.id.desc()),
    ProjectSortOrder.OLDEST_FIRST: (Project.created_at.asc(), Project.id.asc()),
    ProjectSortOrder.NAME_ASC: (func.lower(Project.title).asc(), Project.id.asc()),
    ProjectSortOrder.NAME_DESC: (func.lower(Project.title).desc(), Project.id.desc()),
}


@dataclass
class ProjectFilters:
    """Cumulative (``AND``) criteria restricting a projects listing.

    Every attribute is optional; the ones left to ``None``/empty add no
    restriction at all, which keeps a filter-less call equivalent to the
    historical behaviour of the listing.

    Attributes:
        search: Text searched in the ``search_fields``.
        search_mode: ``EXACT`` (SQL ILIKE) or ``FUZZY`` (in memory, typo tolerant).
        search_fields: Subset of ``name``/``description`` the search targets.
            ``None`` searches both, name first.
        min_score: Minimum similarity score (0-100) of the fuzzy search.
        project_ids: Restrict to this set of project ids.
        status: Exact match on the project status.
        created_by: Exact match on the project author's email.
        is_published: Exact match on the publication flag.
        tag_keys: Keep the projects carrying at least one of these tags.
        created_from: Inclusive lower bound on the creation date.
        created_to: Inclusive upper bound on the creation date.
        updated_from: Inclusive lower bound on the update date.
        updated_to: Inclusive upper bound on the update date.
    """

    search: Optional[str] = None
    search_mode: SearchMode = SearchMode.EXACT
    search_fields: Optional[List[str]] = None
    min_score: float = 70.0
    project_ids: Optional[List[int]] = None
    status: Optional[Status] = None
    created_by: Optional[str] = None
    is_published: Optional[bool] = None
    tag_keys: Optional[List[str]] = None
    created_from: Optional[datetime] = None
    created_to: Optional[datetime] = None
    updated_from: Optional[datetime] = None
    updated_to: Optional[datetime] = None


class ProjectSearchService:
    """
    Applies the text search, the cumulative filters, the sorting and the
    pagination of a projects listing.

    Responsibilities::

        ProjectSearchService
            ├── text search (name, description — name first)
            ├── filters (status + the other project filters, all cumulative)
            ├── sorting (newest / oldest / A-Z / Z-A, in SQL)
            └── pagination (applied after the sorting)

    The service builds the SQL clauses; the caller provides the base query so
    the listing keeps choosing what it selects (full entities for
    ``get_projects``, only the needed columns for ``get_projects_summary``).
    """

    DEFAULT_SORT_ORDER = ProjectSortOrder.NEWEST_FIRST

    def __init__(
        self,
        db: Session,
        filters: Optional[ProjectFilters] = None,
        sort_order: Optional[ProjectSortOrder] = None,
    ) -> None:
        """Configure the search.

        Args:
            db: The database session used for querying.
            filters: The cumulative criteria; ``None`` means "no restriction".
            sort_order: The requested ordering; ``None`` falls back to
                :data:`DEFAULT_SORT_ORDER` (``created_at`` DESC).
        """
        self.db = db
        self.filters = filters or ProjectFilters()
        self.sort_order = sort_order or self.DEFAULT_SORT_ORDER

    # ------------------------------------------------------------------ #
    # Search fields                                                       #
    # ------------------------------------------------------------------ #
    @staticmethod
    def _resolve_search_fields(search_fields: Optional[List[str]]) -> List[str]:
        """Return the public field names to search, defaulting to name + description.

        Raises:
            ValueError: If ``search_fields`` contains an unsupported field name.
        """
        if search_fields is None:
            return list(DEFAULT_PROJECT_SEARCH_FIELDS)
        invalid = [f for f in search_fields if f not in PROJECT_SEARCH_COLUMNS]
        if invalid:
            raise ValueError(
                f"Invalid search field(s): {invalid}. "
                f"Allowed fields: {list(PROJECT_SEARCH_COLUMNS)}"
            )
        return list(search_fields)

    # ------------------------------------------------------------------ #
    # Filters                                                             #
    # ------------------------------------------------------------------ #
    def sql_filters(self) -> list:
        """
        Build the list of cumulative SQLAlchemy clauses of the listing.

        Only the SQL-expressible criteria live here: the ``exact`` text search is
        turned into an ``ILIKE`` clause across the searched columns, whereas the
        ``fuzzy`` search is intentionally NOT added (it is applied in memory,
        exactly like the tasks listing does).

        Returns:
            list: The clauses to pass to ``and_``. Empty when nothing is filtered.
        """
        criteria = self.filters
        filters: list = []

        if criteria.project_ids:
            filters.append(Project.id.in_(criteria.project_ids))
        if criteria.status is not None:
            filters.append(Project.status == criteria.status)
        if criteria.created_by:
            filters.append(Project.created_by == criteria.created_by)
        if criteria.is_published is not None:
            filters.append(Project.is_published == criteria.is_published)

        # Creation/update dates: inclusive bounds applied independently, so a
        # single bound narrows the query on that side only.
        if criteria.created_from is not None:
            filters.append(Project.created_at >= criteria.created_from)
        if criteria.created_to is not None:
            filters.append(Project.created_at <= criteria.created_to)
        if criteria.updated_from is not None:
            filters.append(Project.updated_at >= criteria.updated_from)
        if criteria.updated_to is not None:
            filters.append(Project.updated_at <= criteria.updated_to)

        # Tags: keep the projects carrying at least one of the requested tags,
        # via a correlated EXISTS so no row is duplicated.
        if criteria.tag_keys:
            filters.append(
                select(TagProject.project_id)
                .where(
                    TagProject.project_id == Project.id,
                    TagProject.tag_key.in_(criteria.tag_keys),
                )
                .exists()
            )

        # Exact text search is expressible in SQL; the fuzzy variant is applied
        # in memory, so it must not add a clause here.
        if criteria.search and criteria.search_mode == SearchMode.EXACT:
            like = f"%{criteria.search}%"
            columns = [
                PROJECT_SEARCH_COLUMNS[f]
                for f in self._resolve_search_fields(criteria.search_fields)
            ]
            if columns:
                filters.append(or_(*(column.ilike(like) for column in columns)))

        return filters

    # ------------------------------------------------------------------ #
    # Sorting                                                             #
    # ------------------------------------------------------------------ #
    def order_by_clauses(self) -> tuple:
        """
        Return the ``ORDER BY`` clauses of the selected sort order.

        The clauses always end with ``Project.id`` so two projects sharing the
        same creation date (or the same name) are still ordered deterministically:
        the order cannot change between two identical calls.
        """
        return _ORDER_BY_CLAUSES.get(
            self.sort_order, _ORDER_BY_CLAUSES[self.DEFAULT_SORT_ORDER]
        )

    # ------------------------------------------------------------------ #
    # Fuzzy search                                                        #
    # ------------------------------------------------------------------ #
    def _is_fuzzy(self) -> bool:
        """Whether the in-memory fuzzy ranking has to be applied."""
        return (
            bool(self.filters.search) and self.filters.search_mode == SearchMode.FUZZY
        )

    def _fuzzy_fields(self) -> List[str]:
        """Translate the public search fields into row attributes."""
        return [
            _PROJECT_SEARCH_ATTRIBUTES[f]
            for f in self._resolve_search_fields(self.filters.search_fields)
        ]

    def rank(self, rows: List[Any]) -> List[Any]:
        """
        Rank ``rows`` by fuzzy relevance, best match first.

        ``rows`` must expose the ``title`` and ``description`` attributes (ORM
        entities or a column query selecting them). The name/title is weighted
        above the description, so with an equal similarity a name match is ranked
        first. The ranking is stable: rows with an equal score keep the order they
        were given in, i.e. the SQL ``ORDER BY`` of the selected sort order.
        """
        engine = FuzzySearchEngine(
            min_score=self.filters.min_score,
            searchable_fields=_PROJECT_SEARCH_ATTRIBUTES.values(),
            field_weights=_PROJECT_FIELD_WEIGHTS,
        )
        return [
            result.item
            for result in engine.search_tasks(
                rows, self.filters.search or "", search_fields=self._fuzzy_fields()
            )
        ]

    # ------------------------------------------------------------------ #
    # Query execution                                                     #
    # ------------------------------------------------------------------ #
    def count(self) -> int:
        """
        Count the projects matching the filters.

        A single ``COUNT`` query is used for the SQL path (no search or ``exact``
        search). The ``fuzzy`` path ranks the structurally-filtered projects in
        memory and returns the number of matches above ``min_score``.
        """
        filters = self.sql_filters()
        if self._is_fuzzy():
            rows = self.db.query(Project.id, Project.title, Project.description)
            if filters:
                rows = rows.filter(and_(*filters))
            return len(self.rank(rows.all()))

        query = self.db.query(func.count(Project.id))
        if filters:
            query = query.filter(and_(*filters))
        return query.scalar()

    def fetch(self, query, skip: int = 0, limit: int = 100) -> List[Any]:
        """
        Apply the filters, the ordering and the pagination to ``query``.

        The database performs ``WHERE`` -> ``ORDER BY`` -> ``LIMIT``/``OFFSET``:
        the whole dataset is sorted before being paginated, never the other way
        around.

        The ``fuzzy`` path cannot be expressed in SQL: the structurally-filtered
        projects are loaded **already ordered by the selected sort order**, ranked
        by relevance in memory (name first) and only then sliced — so here too the
        pagination happens last, on the whole matching dataset.

        Args:
            query: The base query (entities or columns). It must select ``title``
                and ``description`` when the fuzzy search is used.
            skip: Number of rows to skip (offset).
            limit: Maximum number of rows to return.

        Returns:
            The rows of the requested page.
        """
        filters = self.sql_filters()
        if filters:
            query = query.filter(and_(*filters))
        query = query.order_by(*self.order_by_clauses())

        if self._is_fuzzy():
            return self.rank(query.all())[skip : skip + limit]

        return query.offset(skip).limit(limit).all()


def get_relevant_task_for_user(project, user_email: str):
    """
    Given a project and a user, return the first relevant task to annotate
    according to user role and annotation logic.
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    high_priority_tasks = []  # user in-progress
    medium_priority_tasks = []  # available in-progress
    pending_tasks = []  # pending tasks

    for step in project.steps:
        for task in step.tasks:

            # Condition 1: tasks in progress by this user (HIGHEST priority)
            if any(
                ann.user_email == user_email
                and ann.annotation_status == Status.IN_PROGRESS
                for ann in task.annotations
            ):
                high_priority_tasks.append(task)
                # TODO: => continue
                break

            # Condition 2: insufficient redundancy (MEDIUM priority)
            other_anns_in_progress = [
                ann
                for ann in task.annotations
                if ann.annotation_status == Status.IN_PROGRESS
                and ann.user_email != user_email
            ]

            if (
                task.status == Status.IN_PROGRESS
                and len(other_anns_in_progress) < task.redundancy
            ):
                medium_priority_tasks.append(task)
                # TODO: => continue
                break

            # Condition 3: pending tasks
            if task.status == Status.PENDING:
                pending_tasks.append(task)

    # ✅ Sort pending tasks:
    # Order:
    # 1. Expired first
    # 2. Then closest expiration date
    # 3. Then no expiration last

    pending_tasks.sort(
        key=lambda t: (
            t.expiration_date is None,
            t.expiration_date > now if t.expiration_date else True,
            t.expiration_date or datetime.max.replace(tzinfo=timezone.utc),
        )
    )

    all_filtered_tasks = high_priority_tasks + medium_priority_tasks + pending_tasks
    # ``tasks_to_annotate`` is a computed, non-persisted attribute read back by
    # ``ProjectListDto``. SQLModel/Pydantic table instances reject assignment of
    # undeclared fields (and ``__pydantic_extra__`` is None for ORM-loaded rows),
    # so set it directly on the instance dict, as SQLAlchemy models allowed.
    object.__setattr__(
        project,
        "tasks_to_annotate",
        [all_filtered_tasks[0]] if all_filtered_tasks else None,
    )
    return project


def get_projects_count(db: Session, filters: ProjectFilters | None = None) -> int:
    """
    Get the count of projects matching the given filters.

    Parameters:
    db (Session): The database session used for querying.
    filters (ProjectFilters | None): The cumulative search/filter criteria.
        ``None`` (default) counts every project, as before.

    Returns:
    int: The number of matching projects.
    """
    return ProjectSearchService(db, filters=filters).count()


def get_projects_summary(
    db: Session,
    request: Request,
    skip: int = 0,
    limit: int = 100,
    filters: ProjectFilters | None = None,
    sort_order: ProjectSortOrder | None = None,
):
    """
    Optimized query for project summary - only fetches required fields.
    Uses a subquery for steps_count instead of loading all steps.

    The optional ``filters``/``sort_order`` are delegated to
    :class:`ProjectSearchService`, which applies them (and the pagination) at the
    database level: ``WHERE`` -> ``ORDER BY`` -> ``LIMIT``/``OFFSET``. Omitting
    them keeps the historical behaviour, except that the rows are now returned in
    a deterministic order (newest first by default) instead of the database's
    arbitrary one.
    """
    start = time.perf_counter()

    # Subquery for steps count
    steps_count_subquery = (
        select(func.count(Step.id))
        .where(Step.project_id == Project.id)
        .correlate(Project)
        .scalar_subquery()
    )

    # Fetch only the columns we need plus the steps count. ``title`` and
    # ``description`` are selected, so the fuzzy ranking can read them back.
    base_query = db.query(
        Project.id,
        Project.created_at,
        Project.created_by,
        Project.title,
        Project.description,
        Project.status,
        steps_count_subquery.label("steps_count"),
    )
    results = ProjectSearchService(db, filters=filters, sort_order=sort_order).fetch(
        base_query, skip=skip, limit=limit
    )
    logger.info("DB query (summary) took %.3fs", time.perf_counter() - start)

    current_user = request.scope.get("user", {})
    roles = current_user.roles
    user_email = current_user.email
    is_admin = Permission.ADMIN_PROJECT.value in roles

    # For non-admin users, fetch relevant tasks separately
    project_ids = [r.id for r in results]
    tasks_by_project = {}

    if not is_admin and project_ids:
        start = time.perf_counter()
        tasks_by_project = _get_relevant_tasks_for_projects(db, project_ids, user_email)
        logger.info(
            "get_relevant_tasks_for_projects took %.3fs", time.perf_counter() - start
        )

    # Build summary objects
    summaries = []
    for row in results:
        task_ids = tasks_by_project.get(row.id) if not is_admin else None
        summaries.append(
            {
                "id": row.id,
                "created_at": row.created_at,
                "created_by": row.created_by,
                "title": row.title,
                "description": row.description,
                "status": row.status,
                "steps_count": row.steps_count or 0,
                "tasks_id_to_annotate": task_ids,
            }
        )

    return summaries


def _get_relevant_tasks_for_projects(
    db: Session, project_ids: list[int], user_email: str
) -> dict[int, list[int]]:
    """
    Efficiently fetch one relevant task per project for a user.
    Returns a dict mapping project_id -> [task_id] or empty list.
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    result = {}
    user_done_annotation_exists = (
        select(1)
        .select_from(AnnotationTask)
        .join(Annotation, AnnotationTask.annotation_id == Annotation.id)
        .where(
            AnnotationTask.task_id == Task.id,
            Annotation.user_email == user_email,
            AnnotationTask.direction == InOutEnum.OUT,
            Annotation.annotation_status == Status.DONE,
        )
        .correlate(Task)
        .exists()
    )
    # Query 1: Tasks in progress by this user (highest priority)
    in_progress_by_user = (
        db.query(Task.id, Step.project_id)
        .join(Step, Task.step_id == Step.id)
        .join(AnnotationTask, Task.id == AnnotationTask.task_id)
        .join(Annotation, AnnotationTask.annotation_id == Annotation.id)
        .filter(
            Step.project_id.in_(project_ids),
            Annotation.user_email == user_email,
            Annotation.annotation_status == Status.IN_PROGRESS,
            AnnotationTask.direction == InOutEnum.OUT,
            ~user_done_annotation_exists,
        )
        .all()
    )

    for task_id, project_id in in_progress_by_user:
        if project_id not in result:
            result[project_id] = [task_id]

    # Projects that still need a task
    remaining_projects = [pid for pid in project_ids if pid not in result]
    if remaining_projects:
        # Query 2: Tasks with insufficient redundancy
        # Subquery: count of in-progress annotations by other users
        other_ann_count = (
            select(func.count(Annotation.id))
            .select_from(AnnotationTask)
            .join(Annotation, AnnotationTask.annotation_id == Annotation.id)
            .where(
                AnnotationTask.task_id == Task.id,
                Annotation.annotation_status == Status.IN_PROGRESS,
                AnnotationTask.direction == InOutEnum.OUT,
                Annotation.user_email != user_email,
            )
            .correlate(Task)
            .scalar_subquery()
        )

        in_progress_tasks = (
            db.query(Task.id, Step.project_id)
            .join(Step, Task.step_id == Step.id)
            .filter(
                Step.project_id.in_(remaining_projects),
                Task.status == Status.IN_PROGRESS,
                other_ann_count < Task.redundancy,
                ~user_done_annotation_exists,  # exclude tasks already completed by this user
            )
            .all()
        )
        for task_id, project_id in in_progress_tasks:
            if project_id not in result:
                result[project_id] = [task_id]

    # Update remaining projects list
    remaining_projects = [pid for pid in project_ids if pid not in result]
    if remaining_projects:
        # Query 3: Pending tasks (prioritize expired ones)
        pending_tasks = (
            db.query(Task.id, Step.project_id, Task.expiration_date)
            .join(Step, Task.step_id == Step.id)
            .filter(
                Step.project_id.in_(remaining_projects),
                Task.status == Status.PENDING,
                ~user_done_annotation_exists,
            )
            .order_by(
                Step.project_id,  # group by project
                case(
                    (Task.expiration_date.is_(None), 1),  # NULLs last
                    else_=0,
                ),
                case(
                    (Task.expiration_date <= now, 0),  # expired first
                    else_=1,
                ),
                asc(Task.expiration_date),
            )
            .order_by(
                Step.project_id,  # group by project
                case(
                    (Task.expiration_date.is_(None), 1),  # NULLs last
                    else_=0,
                ),
                case(
                    (Task.expiration_date <= now, 0),  # expired first
                    else_=1,
                ),
                asc(Task.expiration_date),
            )
            .all()
        )
        for task_id, project_id, expiration_date in pending_tasks:
            if project_id not in result:
                result[project_id] = [task_id]
            elif expiration_date and expiration_date <= now:
                # Expired task takes priority
                result[project_id] = [task_id]
    return result


def get_projects(
    db: Session,
    request: Request,
    skip: int = 0,
    limit: int = 100,
    filters: ProjectFilters | None = None,
    sort_order: ProjectSortOrder | None = None,
):
    """Retrieve the paginated projects, with the same filters/ordering as the summary."""
    start = time.perf_counter()
    base_query = db.query(Project).options(
        selectinload(Project.steps)
        .selectinload(Step.tasks)
        .selectinload(Task.annotations),
        selectinload(Project.medias),
        selectinload(Project.tags),
    )
    projects = ProjectSearchService(db, filters=filters, sort_order=sort_order).fetch(
        base_query, skip=skip, limit=limit
    )
    logger.info("DB query took %.3fs", time.perf_counter() - start)

    current_user = request.scope.get("user", {})
    roles = current_user.roles
    user_email = current_user.email

    if Permission.ADMIN_PROJECT.value not in roles:
        start = time.perf_counter()
        for project in projects:
            get_relevant_task_for_user(project, user_email)
        logger.info(
            "get_relevant_task_for_user loop took %.3fs", time.perf_counter() - start
        )

    return projects


def get_project_by_id_based_on_user_role(
    db: Session, request: Request, project_id: int
):
    project = (
        db.query(Project)
        .options(joinedload(Project.steps).joinedload(Step.tasks))
        .filter(Project.id == project_id)
        .first()
    )

    if not project:
        logger.error("Failed to retrieve project with id: %d", project_id)
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND, resource="Project", id=project_id
        )

    current_user = request.scope.get("user", {})
    user_email = current_user.email

    project = get_relevant_task_for_user(project, user_email)
    return project


def get_project_by_id(db: Session, project_id: int):
    """
    Retrieve a project by its ID, including its tasks.

    Parameters:
    db (Session): The database session used for querying.
    project_id (int): The unique identifier of the project to retrieve.

    Returns:
    Project: The Project object if found, otherwise None.
    """
    return (
        db.query(Project)
        .options(joinedload(Project.steps).joinedload(Step.tasks))
        .filter(Project.id == project_id)
        .first()
    )


def create_project_crud(db: Session, project: ProjectBaseDto):
    """
    Create a new project in the database.

    Parameters:
    db (Session): The database session used for querying.
    project (ProjectBaseDto): The project data transfer object containing project details.

    Returns:
    Project: The newly created Project object.
    """
    db_project = Project(**project.model_dump())
    db.add(db_project)
    db.commit()
    db.refresh(db_project)
    return db_project


def update_project_crud(
    db: Session,
    project: ProjectUpdateDto,
    project_id: int,
    updated_by: str,
):
    """
    Update an existing project in the database.
    Only updates provided (non-None) fields.
    """
    db_project = get_project_by_id(db, project_id)
    if not db_project:
        logger.error("Failed to retrieve project with id: %d", project_id)
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND,
            resource="Project",
            id=project_id,
        )
    update_data = project.model_dump(exclude_unset=True)

    # ✅ add audit fields correctly (DICT syntax)
    update_data["updated_at"] = datetime.now(timezone.utc).replace(tzinfo=None)
    update_data["updated_by"] = updated_by

    for key, value in update_data.items():
        setattr(db_project, key, value)

    db.commit()
    db.refresh(db_project)

    return db_project


def delete_project_crud(db: Session, project_id: int):
    """
    Delete a project from the database.

    Parameters:
    db (Session): The database session used for querying.
    project_id (int): The unique identifier of the project to delete.

    Returns:
    Project: The deleted Project object if the project exists, otherwise None.
    """
    db_project = db.query(Project).filter(Project.id == project_id).first()
    if db_project is not None:
        db.delete(db_project)
        db.commit()
    return db_project


def update_project_status_crud(db: Session, project_id: int, status: Status):
    project = get_project_by_id(db, project_id)
    project.status = status
    project.updated_at = func.now()
    db.commit()
    db.refresh(project)
    return project


def get_project_parameters(db: Session, project_id: int):
    step = db.query(Step).filter(Step.project_id == project_id).first()
    project = get_project_by_id(db, project_id)
    if not step or not project:
        return None

    parameters = {
        "redundancy": step.redundancy,
        "completeness_rate": step.completeness_rate,
        "allow_empty_annotation": step.allow_empty_annotation,
        "max_tasks_per_person": step.max_tasks_per_person,
        "allow_skip": project.allow_skip,
    }
    return parameters


def finish_project_service(db: Session, project_id: int):
    """Mark the project and all related steps and tasks as DONE."""
    project = get_project_by_id(db, project_id)
    if not project:
        logger.error("Failed to retrieve project with id: %d", project_id)
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND, resource="Project", id=project_id
        )
    if project.status == Status.DONE:
        logger.warning("Project %d is already DONE", project_id)
        raise GroundControlException(
            ErrorCode.BAD_REQUEST,
            action="finish",
            resource="project",
            id_part=f" with id {project_id} (already marked as DONE)",
        )
    project.status = Status.DONE
    project.updated_at = func.now()
    for step in project.steps:
        step.status = Status.DONE
        step.updated_at = func.now()
        for task in step.tasks:
            task.status = Status.DONE
            task.updated_at = func.now()
            for annotation in getattr(task, "annotations", []):
                annotation.annotation_status = Status.DONE
                annotation.updated_at = func.now()
    db.commit()
    db.refresh(project)
    return project


def get_progressed_tasks_count_for_project_service(db: Session, project_id: int) -> int:
    """
    Return number of tasks in 'IN_PROGRESS' status for a given project.
    """
    try:
        if not get_project_by_id(db, project_id):
            raise GroundControlException(
                ErrorCode.RESOURCE_NOT_FOUND, resource="Project", id=project_id
            )

        count = (
            db.query(func.count(Task.id))
            .join(Step)
            .filter(Step.project_id == project_id, Task.status == Status.IN_PROGRESS)
            .scalar()
        )

        return count or 0

    except GroundControlException:
        raise
    except Exception as e:
        logger.error(
            "Failed to retrieve progressed task count for project %d: %s",
            project_id,
            e,
        )
        raise GroundControlException(
            ErrorCode.GENERIC_CLIENT_ERROR,
            details="Unexpected error while retrieving task count",
        ) from e


def archive_project_service(db: Session, project_id: int):
    """
    Archive a project and all its related entities (steps, tasks, annotations).
    Sets all statuses to 'ARCHIVED' and preserves previous status where applicable.

    :param db: SQLAlchemy session object.
    :param project_id: ID of the project to archive.
    :raises GroundControlException: If project is not found or unexpected error occurs.
    :return: The archived project object.
    """
    try:
        project = get_project_by_id(db, project_id)
        if not project:
            raise GroundControlException(
                ErrorCode.RESOURCE_NOT_FOUND, resource="Project", id=project_id
            )

        if project.status == Status.DONE:
            logger.warning(
                "Project %d is DONE; cannot archive a finished project.", project_id
            )
            raise GroundControlException(
                ErrorCode.BAD_REQUEST,
                action="archive",
                resource="project",
                id_part=f" with id {project_id} (already marked as DONE, cannot be archived)",
            )

        if project.status == Status.ARCHIVED:
            logger.warning("Project %d is already ARCHIVED", project_id)
            raise GroundControlException(
                ErrorCode.BAD_REQUEST,
                action="archive",
                resource="project",
                id_part=f" with id {project_id} (already marked as ARCHIVED)",
            )

        logger.info("Archiving project %d...", project_id)

        # Archive project
        project.previous_status = project.status
        project.status = Status.ARCHIVED

        for step in project.steps:
            step.previous_status = step.status
            step.status = Status.ARCHIVED

            for task in step.tasks:
                task.previous_status = task.status
                task.status = Status.ARCHIVED

                for annotation in getattr(task, "annotations", []):
                    annotation.previous_status = annotation.annotation_status
                    annotation.annotation_status = Status.ARCHIVED

        db.commit()
        db.refresh(project)

        logger.info("Project %d archived successfully.", project_id)
        return project

    except GroundControlException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to archive project %d: %s", project_id, e)
        raise GroundControlException(
            ErrorCode.GENERIC_CLIENT_ERROR,
            details=f"Unexpected error while archiving project {project_id}",
        ) from e


def unarchive_project_service(db: Session, project_id: int):
    """
    Unarchive a previously archived project and all its related entities.
    Reverts their statuses from 'ARCHIVED' back to the saved previous_status values.

    :param db: SQLAlchemy session object.
    :param project_id: ID of the project to restore.
    :raises GroundControlException: If project not found, not archived, or unexpected error occurs.
    :return: The restored project object.
    """
    try:
        project = get_project_by_id(db, project_id)
        if not project:
            raise GroundControlException(
                ErrorCode.RESOURCE_NOT_FOUND, resource="Project", id=project_id
            )

        if project.status != Status.ARCHIVED:
            logger.warning("Project %d is not archived; cannot restore.", project_id)
            raise GroundControlException(
                ErrorCode.BAD_REQUEST,
                action="restore",
                resource="project",
                id_part=f" with id {project_id} (not archived)",
            )

        logger.info("Restoring archived project %d...", project_id)

        project.status = project.previous_status
        project.previous_status = None

        for step in project.steps:
            step.status = step.previous_status
            step.previous_status = None

            for task in step.tasks:
                task.status = task.previous_status
                task.previous_status = None

                for annotation in getattr(task, "annotations", []):
                    annotation.annotation_status = annotation.previous_status
                    annotation.previous_status = None

        db.commit()
        db.refresh(project)

        logger.info("Project %d restored successfully.", project_id)
        return project

    except GroundControlException:
        raise
    except Exception as e:
        db.rollback()
        logger.error("Failed to restore project %d: %s", project_id, e)
        raise GroundControlException(
            ErrorCode.GENERIC_CLIENT_ERROR,
            details=f"Unexpected error while restoring project {project_id}",
        ) from e
