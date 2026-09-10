"""
Search, filtering, sorting and pagination of the projects.

This module mirrors the philosophy already used to list the tasks of a step
(``read_step_tasks`` / ``task_service``):

* every structural filter is expressed in SQL and the clauses are **cumulative**
  (``AND``), shared between the ``COUNT`` query and the paginated one so both
  always stay consistent;
* the ``exact`` text search becomes an ``ILIKE`` clause, the ``fuzzy`` one is
  delegated to the shared :class:`FuzzySearchEngine` of ``utils.fuzzy_search``;
* the ordering is applied by the database **before** ``LIMIT``/``OFFSET``, so a
  page always reflects the ranking of the whole dataset, never a re-ordering of
  a page.

The public search fields are ``name`` and ``description``; ``name`` maps to the
``Project.title`` column (the project's name in the API/UI) and is the priority
field of the ranking: with an equal similarity, a match on the name is ranked
above a match on the description.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, List, Optional

from sqlalchemy import and_, func, or_, select

from ina_ground_control.constants.enums import (
    ProjectSortOrder,
    SearchMode,
    Status,
)
from ina_ground_control.models.project_model import Project
from ina_ground_control.models.tag_project_association import TagProject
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
    project_ids: Optional[List[int]] = field(default=None)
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
        db,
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
        return bool(self.filters.search) and self.filters.search_mode == SearchMode.FUZZY

    def _fuzzy_engine(self) -> FuzzySearchEngine:
        """Build the engine searching the project columns, name weighted first."""
        return FuzzySearchEngine(
            min_score=self.filters.min_score,
            searchable_fields=_PROJECT_SEARCH_ATTRIBUTES.values(),
            field_weights=_PROJECT_FIELD_WEIGHTS,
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
        entities or a column query selecting them). The ranking is stable: rows
        with an equal score keep the order they were given in, i.e. the SQL
        ``ORDER BY`` of the selected sort order.
        """
        engine = self._fuzzy_engine()
        return [
            result.item
            for result in engine.search_tasks(
                rows, self.filters.search, search_fields=self._fuzzy_fields()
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
            rows = (
                self.db.query(Project.id, Project.title, Project.description)
                .filter(and_(*filters))
                .all()
            )
            return len(self.rank(rows))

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
