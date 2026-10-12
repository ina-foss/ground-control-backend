"""
Fuzzy search utilities for task searching using rapidfuzz.

This module provides fuzzy string matching capabilities to improve search functionality
by allowing for typos, partial matches, accent-insensitive matching, and similar variations.
"""

import logging
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from rapidfuzz import fuzz, process

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"\w+")


def strip_accents(text: str) -> str:
    """Remove accents/diacritics from a string (é -> e, ç -> c, etc.)."""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def _normalize(text: str) -> str:
    """Lowercase, strip accents and collapse whitespace."""
    return " ".join(strip_accents(text).lower().split())


@dataclass
class FuzzySearchResult:
    """Container for fuzzy search results with scoring information.

    Attributes:
        item: The matched item.
        score: The raw similarity score of ``matched_field`` (0-100), the value
            compared against the engine's ``min_score``.
        matched_field: The field that produced the best (weighted) score.
        weighted_score: The score once the field weight is applied; ``None`` when
            no weighting is in play, in which case ``score`` is used for ranking.
    """

    item: Any
    score: float
    matched_field: str
    weighted_score: float | None = None

    @property
    def ranking_score(self) -> float:
        """Score used to rank the results (weighted when a weighting applies)."""
        return self.score if self.weighted_score is None else self.weighted_score


class FuzzySearchEngine:
    """
    Engine for performing fuzzy search operations on a list of items.

    Handles fuzzy string matching with accent normalization,
    allowing for typos and partial matches.

    The searchable attributes default to the ``Task`` ones, but any other entity
    can be searched by passing ``searchable_fields`` (e.g. the projects' title /
    description). ``field_weights`` lets a field weigh more than the others in
    the ranking, so a match on a "main" field (a title/name) is ranked above an
    equally good match on a secondary field (a description).
    """

    # Task fields that can be fuzzy-searched (and the default when none is given).
    LIST_SEARCHABLE_FIELDS: tuple[str, ...] = ("name", "instruction", "documentation")

    def __init__(
        self,
        min_score: float = 75.0,
        searchable_fields: Iterable[str] | None = None,
        field_weights: dict[str, float] | None = None,
    ):
        """Configure the engine.

        Args:
            min_score: Minimum (unweighted) similarity score for an item to match.
            searchable_fields: Attribute names the engine may search. Defaults to
                the task fields (:data:`SEARCHABLE_FIELDS`).
            field_weights: Optional per-field ranking multipliers. Fields without
                an entry weigh ``1.0``. Weights only affect the ranking, never
                whether an item matches.
        """
        self.min_score = min_score
        self.searchable_fields: tuple[str, ...] = (
            tuple(searchable_fields)
            if searchable_fields is not None
            else self.LIST_SEARCHABLE_FIELDS
        )
        self.field_weights: dict[str, float] = field_weights or {}

    def _resolve_search_fields(
        self, search_fields: list[str] | None
    ) -> tuple[str, ...]:
        """Validate ``search_fields`` and fall back to all searchable fields.

        Args:
            search_fields: Subset of :attr:`searchable_fields` to search, or
                ``None`` to search them all.

        Returns:
            The tuple of fields to search (all of them when ``None``).

        Raises:
            ValueError: If any provided field is not searchable.
        """
        if search_fields is None:
            return self.searchable_fields

        invalid = [f for f in search_fields if f not in self.searchable_fields]
        if invalid:
            raise ValueError(
                f"Invalid search field(s): {invalid}. "
                f"Allowed fields: {list(self.searchable_fields)}"
            )
        return tuple(search_fields)

    def search_tasks(
        self,
        tasks: list[Any],
        search_query: str,
        search_fields: list[str] | None = None,
    ) -> list[FuzzySearchResult]:
        """
        Search through the items' textual fields using fuzzy matching.

        Args:
            tasks: The items to search (tasks by default, any entity exposing the
                configured ``searchable_fields``).
            search_query: The query string.
            search_fields: Subset of :attr:`searchable_fields` to search. When
                ``None`` (default) all of them are searched.

        Returns:
            FuzzySearchResult list sorted by (weighted) score, highest first. The
            sort is stable, so items with an equal score keep the order in which
            they were passed in (typically the caller's SQL ``ORDER BY``).

        Raises:
            ValueError: If ``search_fields`` contains an unsupported field name.
        """
        fields = self._resolve_search_fields(search_fields)
        if not search_query or not tasks:
            return []

        results = []
        search_query_lower = search_query.lower().strip()

        for task in tasks:
            best_score = 0.0
            best_weighted = 0.0
            best_field = None

            # Search across the requested textual fields. The best field is the
            # one with the highest weighted score, so a weighted "main" field
            # (e.g. a name/title) wins over an equally good secondary match.
            for field in fields:
                value = getattr(task, field, None)
                if not value:
                    continue
                score = self._best_score(search_query_lower, value.lower())
                weighted = score * self.field_weights.get(field, 1.0)
                if weighted > best_weighted:
                    best_score = score
                    best_weighted = weighted
                    best_field = field

            if best_field is not None and best_score >= self.min_score:
                results.append(
                    FuzzySearchResult(
                        item=task,
                        score=best_score,
                        matched_field=best_field,
                        weighted_score=best_weighted if self.field_weights else None,
                    )
                )

        results.sort(key=lambda x: x.ranking_score, reverse=True)

        logger.debug(
            "Fuzzy search for '%s' found %d results (threshold: %.1f)",
            search_query,
            len(results),
            self.min_score,
        )

        return results

    def _best_score(self, query: str, target: str) -> float:
        """Return the similarity (0-100) of ``query`` to ``target``, accent-insensitive.

        - A query contained as is in the target scores 100, whatever the target
          length (same semantics as the exact ``ILIKE`` search).
        - Otherwise each query word is compared to the closest target word (or
          word prefix) and the per-word scores are averaged, so a typo'd word
          still matches while a mere shared prefix does not (``dev`` vs ``demo``).
        - A single-word query is also compared to the whole target, to match
          glued words (``corpusradio`` vs ``corpus radio``). A multi-word query
          relies on its words only: a missing word keeps it under the threshold.

        ``WRatio``, ``partial_ratio`` and ``token_*_ratio`` are intentionally
        excluded: they are too permissive for short queries (``dev`` scores 72
        against ``demo app``) and ``WRatio`` caps long targets at 60, hiding the
        projects whose long title/description does contain the query.
        """
        query = _normalize(query)
        target = _normalize(target)
        if not query or not target:
            return 0.0
        if query in target:
            return 100.0

        target_words = set(_WORD_RE.findall(target))
        query_words = _WORD_RE.findall(query)
        word_score = 0.0
        if target_words and query_words:
            word_score = sum(
                self._best_word_score(word, target_words) for word in query_words
            ) / len(query_words)

        if len(query_words) > 1:
            return word_score
        return max(word_score, fuzz.ratio(query, target))

    @staticmethod
    def _best_word_score(word: str, target_words: set[str]) -> float:
        """Best ratio of ``word`` against a target word or its same-length prefix.

        Target words noticeably shorter than ``word`` are ignored: a short word
        is a prefix of the query rather than a typo of it, and would otherwise
        score high on short queries (``de`` scores 80 against ``dev``). One
        missing character is tolerated per 4 characters of ``word``, so a typo
        with an extra letter still matches (``corpuss`` vs ``corpus``).
        """
        min_length = len(word) - len(word) // 4
        candidates = {t for t in target_words if len(t) >= min_length}
        candidates.update(t[: len(word)] for t in target_words if len(t) > len(word))
        match = process.extractOne(word, candidates, scorer=fuzz.ratio)
        return match[1] if match else 0.0


class TaskSearchService:
    """
    Applies search (exact or fuzzy), sorting and pagination on a list of tasks.

    This separates search logic from the repository's DB query building.
    """

    @staticmethod
    def apply(
        tasks: list[Any],
        search: str | None = None,
        search_mode: str = "exact",
        min_score: float = 75.0,
        sort_by: str = "created_at",
        sort_order: str = "desc",
        page: int = 0,
        size: int = 10,
    ) -> tuple[list[Any], int]:
        """
        Filter, sort and paginate tasks.

        Args:
            tasks: Pre-filtered task list from the repository.
            search: Search query string.
            search_mode: 'exact' or 'fuzzy'.
            min_score: Minimum similarity score for fuzzy search (0-100).
            sort_by: 'name', 'created_at', or 'score' (fuzzy only).
            sort_order: 'asc' or 'desc'.
            page: Page number (0-based).
            size: Page size.

        Returns:
            (paginated_tasks, total_count)
        """
        if search and search_mode == "fuzzy":
            engine = FuzzySearchEngine(min_score=min_score)
            fuzzy_results = engine.search_tasks(tasks, search)
            filtered = [r.item for r in fuzzy_results]
        else:
            filtered = list(tasks)

        total = len(filtered)

        # Sort
        if sort_by != "score":
            reverse = sort_order == "desc"
            if sort_by == "name":
                filtered.sort(key=lambda t: t.name, reverse=reverse)
            else:
                filtered.sort(key=lambda t: t.created_at, reverse=reverse)

        # Paginate
        offset = page * size
        return filtered[offset : offset + size], total
