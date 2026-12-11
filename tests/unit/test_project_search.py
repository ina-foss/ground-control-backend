"""Unit tests for searching, filtering, sorting and paginating the projects."""

# pylint: disable=redefined-outer-name
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

# The schemas package has a pre-existing import cycle
# (project -> media -> task -> step -> project) that only resolves when the
# entry point is not ``project_schemas``; importing ``task_schemas`` first is
# what the other project test modules end up doing indirectly.
import ina_ground_control.schemas.task_schemas  # noqa: F401  pylint: disable=unused-import
from ina_ground_control.constants.enums import ProjectSortOrder, SearchMode, Status
from ina_ground_control.constants.roles import Permission
from ina_ground_control.models import Base
from ina_ground_control.models.project_model import Project
from ina_ground_control.models.tag_model import Tag
from ina_ground_control.models.tag_project_association import TagProject
from ina_ground_control.services.project_service import (
    ProjectFilters,
    ProjectSearchService,
    delete_project_crud,
    get_projects_count,
    get_projects_summary,
)

NOW = datetime.now(timezone.utc).replace(tzinfo=None)

# Distinct, strictly increasing creation dates for the seeded projects.
CREATED_1 = NOW - timedelta(days=10)
CREATED_2 = NOW - timedelta(days=8)
CREATED_3 = NOW - timedelta(days=6)
CREATED_4 = NOW - timedelta(days=4)

ALICE = "alice@example.com"
BOB = "bob@example.com"


@pytest.fixture()
def db_session():
    """Fresh in-memory SQLite session per test for isolation."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = session_factory()
    _seed_projects(session)
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture()
def request_stub():
    """Minimal request exposing a user who can read every project, as the summary service expects."""
    return SimpleNamespace(
        scope={
            "user": SimpleNamespace(email=ALICE, roles=[Permission.READ_PROJECTS.value])
        }
    )


def _project(title, description, **kwargs):
    """Build a project with the columns the listing relies on."""
    defaults = {
        "status": Status.DRAFT,
        "created_by": ALICE,
        "is_published": False,
        "empty_annotations": False,
        "allow_skip": False,
    }
    defaults.update(kwargs)
    return Project(title=title, description=description, **defaults)


def _seed_projects(db: Session) -> None:
    """Seed 4 projects with distinct titles, descriptions, dates and statuses.

    Only "Corpus radio" and "Corpus TV" carry "corpus" in their title; the word
    "sonore" only lives in a description, so the per-field search can be
    asserted precisely.
    """
    db.add_all(
        [
            _project(
                "Corpus radio",
                "Annotation des emissions",
                status=Status.DRAFT,
                created_at=CREATED_1,
                created_by=ALICE,
                is_published=True,
            ),
            _project(
                "Archive photo",
                "Indexation du corpus sonore",
                status=Status.IN_PROGRESS,
                created_at=CREATED_2,
                created_by=BOB,
            ),
            _project(
                "corpus TV",
                "Segmentation des journaux",
                status=Status.DRAFT,
                created_at=CREATED_3,
                created_by=ALICE,
            ),
            _project(
                "Base musique",
                "Transcription des paroles",
                status=Status.DONE,
                created_at=CREATED_4,
                created_by=BOB,
            ),
        ]
    )
    db.commit()

    # One tag on "Corpus radio" only, to assert the tag filter.
    db.add(Tag(key="radio", value="Radio"))
    db.flush()
    radio = db.query(Project).filter(Project.title == "Corpus radio").one()
    db.add(TagProject(tag_key="radio", project_id=radio.id))
    db.commit()


def _titles(db, request, **kwargs):
    """Return the titles of a projects page, in the order the service returns them."""
    return [row["title"] for row in get_projects_summary(db, request, **kwargs)]


# --------------------------------------------------------------------------- #
# A. Search                                                                    #
# --------------------------------------------------------------------------- #
def test_search_on_title_is_partial_and_case_insensitive(db_session, request_stub):
    filters = ProjectFilters(search="corpus", search_fields=["title"])

    assert set(_titles(db_session, request_stub, filters=filters)) == {
        "Corpus radio",
        "corpus TV",
    }
    assert get_projects_count(db_session, filters=filters) == 2


def test_search_on_description(db_session, request_stub):
    filters = ProjectFilters(search="sonore", search_fields=["description"])

    assert _titles(db_session, request_stub, filters=filters) == ["Archive photo"]
    assert get_projects_count(db_session, filters=filters) == 1


def test_default_search_covers_title_and_description(db_session, request_stub):
    # "corpus" is in two titles and in one description -> the three of them match.
    filters = ProjectFilters(search="corpus")

    assert set(_titles(db_session, request_stub, filters=filters)) == {
        "Corpus radio",
        "corpus TV",
        "Archive photo",
    }
    assert get_projects_count(db_session, filters=filters) == 3


def test_fuzzy_search_keeps_the_sort_order(db_session, request_stub):
    # An exact title match created long ago must not jump ahead of more recent,
    # looser matches: the relevance filters the projects, the sort order ranks them.
    db_session.add_all(
        [
            _project("Demo", "", created_at=NOW - timedelta(days=100)),
            _project("Projet demo radio", "", created_at=NOW - timedelta(days=2)),
            _project("Autre", "Projet de demo", created_at=NOW - timedelta(days=1)),
        ]
    )
    db_session.commit()

    filters = ProjectFilters(search="demo", search_mode=SearchMode.FUZZY, min_score=70)

    assert _titles(db_session, request_stub, filters=filters) == [
        "Autre",
        "Projet demo radio",
        "Demo",
    ]
    assert _titles(
        db_session,
        request_stub,
        filters=filters,
        sort_order=ProjectSortOrder.TITLE_ASC,
    ) == ["Autre", "Demo", "Projet demo radio"]


def test_fuzzy_search_tolerates_typos(db_session, request_stub):
    filters = ProjectFilters(
        search="Corpuss raddio", search_mode=SearchMode.FUZZY, min_score=70
    )
    titles = _titles(db_session, request_stub, filters=filters)

    # The typo'd query still finds the intended project, while the unrelated
    # ones stay out.
    assert "Corpus radio" in titles
    assert "Base musique" not in titles
    # The count and the listing always agree on the fuzzy path too.
    assert get_projects_count(db_session, filters=filters) == len(titles)


def test_fuzzy_search_high_min_score_excludes_loose_matches(db_session, request_stub):
    filters = ProjectFilters(
        search="zzzzzz", search_mode=SearchMode.FUZZY, min_score=90
    )

    assert _titles(db_session, request_stub, filters=filters) == []
    assert get_projects_count(db_session, filters=filters) == 0


def test_search_without_text_returns_everything(db_session, request_stub):
    assert len(_titles(db_session, request_stub, filters=ProjectFilters())) == 4
    assert get_projects_count(db_session, filters=ProjectFilters()) == 4
    # Backward compatible calls (no filters at all) behave the same.
    assert len(_titles(db_session, request_stub)) == 4
    assert get_projects_count(db_session) == 4


def test_search_without_result(db_session, request_stub):
    filters = ProjectFilters(search="zzzzzz")

    assert _titles(db_session, request_stub, filters=filters) == []
    assert get_projects_count(db_session, filters=filters) == 0


def test_invalid_search_field_raises(db_session):
    # Only ``title``/``description`` are searchable columns of a project.
    with pytest.raises(ValueError, match="Invalid search field"):
        ProjectSearchService(
            db_session, filters=ProjectFilters(search="x", search_fields=["name"])
        ).count()


LONG_TEXT = "Lorem ipsum dolor sit amet, consectetur adipiscing elit. " * 40


def _fuzzy(search: str, **kwargs) -> ProjectFilters:
    """Fuzzy filters with the API defaults (``min_score`` 70)."""
    return ProjectFilters(
        search=search, search_mode=SearchMode.FUZZY, min_score=70, **kwargs
    )


@pytest.mark.parametrize("search_mode", [SearchMode.FUZZY, SearchMode.EXACT])
def test_dev_search_does_not_return_demo_projects(
    db_session, request_stub, search_mode
):
    db_session.add_all(
        [
            _project("Projet dev", "rien", created_at=NOW),
            _project("Demo Project", "demo app", created_at=NOW),
            _project("demo", "Une demo", created_at=NOW),
            _project("Autre", "Environnement de dev", created_at=NOW),
        ]
    )
    db_session.commit()

    filters = ProjectFilters(search="dev", search_mode=search_mode, min_score=70)
    titles = _titles(db_session, request_stub, filters=filters)

    assert set(titles) == {"Projet dev", "Autre"}
    assert get_projects_count(db_session, filters=filters) == 2


def test_fuzzy_search_finds_a_project_with_a_very_long_title(db_session, request_stub):
    long_title = f"{LONG_TEXT} projet dev {LONG_TEXT}"
    db_session.add(_project(long_title, "rien", created_at=NOW))
    db_session.commit()

    assert _titles(db_session, request_stub, filters=_fuzzy("dev")) == [long_title]
    assert get_projects_count(db_session, filters=_fuzzy("dev")) == 1


def test_fuzzy_search_finds_a_project_with_a_very_long_description(
    db_session, request_stub
):
    db_session.add(
        _project("Autre", f"{LONG_TEXT} environnement dev {LONG_TEXT}", created_at=NOW)
    )
    db_session.commit()

    assert _titles(db_session, request_stub, filters=_fuzzy("dev")) == ["Autre"]


def test_fuzzy_search_tolerates_typos_in_a_long_description(db_session, request_stub):
    db_session.add(
        _project("Autre", f"{LONG_TEXT} developpement {LONG_TEXT}", created_at=NOW)
    )
    db_session.commit()

    assert _titles(db_session, request_stub, filters=_fuzzy("devlopement")) == ["Autre"]


@pytest.mark.parametrize(
    "search_fields, expected",
    [
        (None, {"Projet dev", "Autre"}),
        (["title"], {"Projet dev"}),
        (["description"], {"Autre"}),
    ],
)
def test_fuzzy_search_matches_title_or_description(
    db_session, request_stub, search_fields, expected
):
    db_session.add_all(
        [
            _project("Projet dev", "rien", created_at=NOW),
            _project("Autre", "Environnement de dev", created_at=NOW),
        ]
    )
    db_session.commit()

    filters = _fuzzy("dev", search_fields=search_fields)
    assert set(_titles(db_session, request_stub, filters=filters)) == expected


def test_fuzzy_search_requires_every_query_word(db_session, request_stub):
    # "corpus" matches, "xyz" does not: the project is not a relevant result.
    filters = _fuzzy("corpus xyz")

    assert _titles(db_session, request_stub, filters=filters) == []


# --------------------------------------------------------------------------- #
# B. Status                                                                 #
# --------------------------------------------------------------------------- #
def test_filter_by_status(db_session, request_stub):
    filters = ProjectFilters(status=Status.DRAFT)

    assert set(_titles(db_session, request_stub, filters=filters)) == {
        "Corpus radio",
        "corpus TV",
    }
    assert get_projects_count(db_session, filters=filters) == 2


def test_search_and_status_are_combined(db_session, request_stub):
    # "corpus" matches 3 projects, only 2 of them are DRAFT.
    filters = ProjectFilters(search="corpus", status=Status.DRAFT)

    assert set(_titles(db_session, request_stub, filters=filters)) == {
        "Corpus radio",
        "corpus TV",
    }
    # The description-only match (IN_PROGRESS) is excluded by the status.
    filters_in_progress = ProjectFilters(search="corpus", status=Status.IN_PROGRESS)
    assert _titles(db_session, request_stub, filters=filters_in_progress) == [
        "Archive photo"
    ]


# --------------------------------------------------------------------------- #
# C. Cumulative filters                                                        #
# --------------------------------------------------------------------------- #
def test_filters_are_cumulative(db_session, request_stub):
    # search=corpus (3) AND status=DRAFT (2) AND created_by=alice (2) AND
    # is_published=True -> only "Corpus radio" satisfies all of them.
    filters = ProjectFilters(
        search="corpus",
        status=Status.DRAFT,
        created_by=ALICE,
        is_published=True,
    )

    assert _titles(db_session, request_stub, filters=filters) == ["Corpus radio"]
    assert get_projects_count(db_session, filters=filters) == 1


def test_cumulative_filters_can_exclude_everything(db_session, request_stub):
    # "corpus" matches no DONE project: the conditions are ANDed, not ORed.
    filters = ProjectFilters(search="corpus", status=Status.DONE)

    assert _titles(db_session, request_stub, filters=filters) == []
    assert get_projects_count(db_session, filters=filters) == 0


def test_filter_by_created_by_and_dates(db_session, request_stub):
    filters = ProjectFilters(created_by=ALICE, created_from=CREATED_2)

    assert _titles(db_session, request_stub, filters=filters) == ["corpus TV"]


def test_filter_by_tag_and_ids(db_session, request_stub):
    tagged = db_session.query(Project).filter(Project.title == "Corpus radio").one()

    assert _titles(
        db_session, request_stub, filters=ProjectFilters(tag_keys=["radio"])
    ) == ["Corpus radio"]
    assert _titles(
        db_session, request_stub, filters=ProjectFilters(project_ids=[tagged.id])
    ) == ["Corpus radio"]
    # Cumulated with a status that the tagged project does not have -> empty.
    assert (
        _titles(
            db_session,
            request_stub,
            filters=ProjectFilters(tag_keys=["radio"], status=Status.DONE),
        )
        == []
    )


def test_fuzzy_search_combines_with_filters(db_session, request_stub):
    filters = ProjectFilters(
        search="Corpuss raddio",
        search_mode=SearchMode.FUZZY,
        min_score=70,
        status=Status.DONE,
    )

    assert _titles(db_session, request_stub, filters=filters) == []
    assert get_projects_count(db_session, filters=filters) == 0


# --------------------------------------------------------------------------- #
# D. Sorting                                                                   #
# --------------------------------------------------------------------------- #
def test_sort_newest_first(db_session, request_stub):
    assert _titles(
        db_session, request_stub, sort_order=ProjectSortOrder.NEWEST_FIRST
    ) == ["Base musique", "corpus TV", "Archive photo", "Corpus radio"]


def test_sort_oldest_first(db_session, request_stub):
    assert _titles(
        db_session, request_stub, sort_order=ProjectSortOrder.OLDEST_FIRST
    ) == ["Corpus radio", "Archive photo", "corpus TV", "Base musique"]


def test_sort_title_ascending_is_case_insensitive(db_session, request_stub):
    assert _titles(db_session, request_stub, sort_order=ProjectSortOrder.TITLE_ASC) == [
        "Archive photo",
        "Base musique",
        "Corpus radio",
        "corpus TV",
    ]


def test_sort_title_descending(db_session, request_stub):
    assert _titles(
        db_session, request_stub, sort_order=ProjectSortOrder.TITLE_DESC
    ) == [
        "corpus TV",
        "Corpus radio",
        "Base musique",
        "Archive photo",
    ]


def test_default_sort_order_is_newest_first(db_session, request_stub):
    assert _titles(db_session, request_stub) == _titles(
        db_session, request_stub, sort_order=ProjectSortOrder.NEWEST_FIRST
    )


def test_sorting_applies_to_the_filtered_set(db_session, request_stub):
    titles = _titles(
        db_session,
        request_stub,
        filters=ProjectFilters(status=Status.DRAFT),
        sort_order=ProjectSortOrder.TITLE_ASC,
    )

    assert titles == ["Corpus radio", "corpus TV"]


# --------------------------------------------------------------------------- #
# E. Sorting happens before the pagination                                     #
# --------------------------------------------------------------------------- #
@pytest.fixture()
def paginated_session(db_session):
    """Add enough projects to span several pages, with shuffled titles/dates."""
    db_session.query(TagProject).delete()
    db_session.query(Project).delete()
    db_session.commit()

    # Insertion order is deliberately neither alphabetical nor chronological.
    seeds = [
        ("Delta", 5),
        ("Alpha", 1),
        ("India", 9),
        ("Charlie", 3),
        ("Golf", 7),
        ("Bravo", 2),
        ("Juliett", 10),
        ("Foxtrot", 6),
        ("Hotel", 8),
        ("Echo", 4),
    ]
    db_session.add_all(
        [
            _project(name, f"description {name}", created_at=NOW - timedelta(days=day))
            for name, day in seeds
        ]
    )
    db_session.commit()
    return db_session


@pytest.mark.parametrize(
    "sort_order",
    [
        ProjectSortOrder.NEWEST_FIRST,
        ProjectSortOrder.OLDEST_FIRST,
        ProjectSortOrder.TITLE_ASC,
        ProjectSortOrder.TITLE_DESC,
    ],
)
def test_pages_follow_the_global_ordering(paginated_session, request_stub, sort_order):
    # Reference: the whole dataset sorted in a single call.
    expected = _titles(
        paginated_session, request_stub, sort_order=sort_order, skip=0, limit=100
    )
    assert len(expected) == 10

    paged = []
    for page in range(4):
        paged += _titles(
            paginated_session,
            request_stub,
            sort_order=sort_order,
            skip=page * 3,
            limit=3,
        )

    # Concatenating the pages rebuilds the global ordering: the sort happens on
    # the whole dataset before the pagination, not inside a page.
    assert paged == expected


def test_first_page_is_the_global_head_not_a_local_sort(
    paginated_session, request_stub
):
    # A-Z over the 10 projects: the first page must hold the 3 global firsts,
    # which are not the 3 first inserted rows sorted locally.
    assert _titles(
        paginated_session,
        request_stub,
        sort_order=ProjectSortOrder.TITLE_ASC,
        skip=0,
        limit=3,
    ) == ["Alpha", "Bravo", "Charlie"]
    assert _titles(
        paginated_session,
        request_stub,
        sort_order=ProjectSortOrder.TITLE_DESC,
        skip=0,
        limit=3,
    ) == ["Juliett", "India", "Hotel"]
    # Newest first: the most recent project (1 day old) opens the listing.
    assert _titles(
        paginated_session,
        request_stub,
        sort_order=ProjectSortOrder.NEWEST_FIRST,
        skip=0,
        limit=3,
    ) == ["Alpha", "Bravo", "Charlie"]


def test_count_is_independent_from_the_page(paginated_session, request_stub):
    assert get_projects_count(paginated_session) == 10
    assert len(_titles(paginated_session, request_stub, skip=0, limit=3)) == 3


# --------------------------------------------------------------------------- #
# F. Deterministic / stable ordering                                           #
# --------------------------------------------------------------------------- #
@pytest.fixture()
def ties_session(db_session):
    """Replace the seed with projects sharing the same date and the same title."""
    db_session.query(TagProject).delete()
    db_session.query(Project).delete()
    db_session.commit()
    db_session.add_all(
        [
            _project("Meme nom", f"description {i}", created_at=CREATED_1)
            for i in range(5)
        ]
    )
    db_session.commit()
    return db_session


@pytest.mark.parametrize(
    "sort_order",
    [
        ProjectSortOrder.NEWEST_FIRST,
        ProjectSortOrder.OLDEST_FIRST,
        ProjectSortOrder.TITLE_ASC,
        ProjectSortOrder.TITLE_DESC,
    ],
)
def test_ties_are_broken_by_id(ties_session, request_stub, sort_order):
    ids = [
        row["id"]
        for row in get_projects_summary(
            ties_session, request_stub, sort_order=sort_order
        )
    ]

    expected = sorted(
        ids,
        reverse=sort_order
        in (
            ProjectSortOrder.NEWEST_FIRST,
            ProjectSortOrder.TITLE_DESC,
        ),
    )
    assert ids == expected


def test_repeated_calls_return_the_same_order(ties_session, request_stub):
    orders = [
        [row["id"] for row in get_projects_summary(ties_session, request_stub)]
        for _ in range(5)
    ]

    assert all(order == orders[0] for order in orders)


def test_paginated_ties_never_repeat_nor_skip_a_project(ties_session, request_stub):
    page_1 = [
        row["id"]
        for row in get_projects_summary(ties_session, request_stub, skip=0, limit=2)
    ]
    page_2 = [
        row["id"]
        for row in get_projects_summary(ties_session, request_stub, skip=2, limit=2)
    ]
    page_3 = [
        row["id"]
        for row in get_projects_summary(ties_session, request_stub, skip=4, limit=2)
    ]

    assert len(page_1 + page_2 + page_3) == len(set(page_1 + page_2 + page_3)) == 5


# --------------------------------------------------------------------------- #
# H. Creation                                                                  #
# --------------------------------------------------------------------------- #
def test_created_project_lands_at_the_right_position_newest_first(
    db_session, request_stub
):
    db_session.add(_project("Nouveau projet", "tout frais", created_at=NOW))
    db_session.commit()

    titles = _titles(db_session, request_stub, sort_order=ProjectSortOrder.NEWEST_FIRST)

    # The selected ordering is kept and the newcomer opens the listing.
    assert titles[0] == "Nouveau projet"
    assert titles[1:] == ["Base musique", "corpus TV", "Archive photo", "Corpus radio"]


def test_created_project_lands_at_its_alphabetical_position(db_session, request_stub):
    db_session.add(_project("Base video", "tout frais", created_at=NOW))
    db_session.commit()

    titles = _titles(db_session, request_stub, sort_order=ProjectSortOrder.TITLE_ASC)

    assert titles == [
        "Archive photo",
        "Base musique",
        "Base video",
        "Corpus radio",
        "corpus TV",
    ]


# --------------------------------------------------------------------------- #
# I. Deletion                                                                  #
# --------------------------------------------------------------------------- #
def test_deletion_keeps_the_order_of_the_remaining_projects(db_session, request_stub):
    before = _titles(db_session, request_stub, sort_order=ProjectSortOrder.TITLE_ASC)
    deleted = db_session.query(Project).filter(Project.title == "Base musique").one()

    delete_project_crud(db_session, deleted.id)

    after = _titles(db_session, request_stub, sort_order=ProjectSortOrder.TITLE_ASC)
    assert after == [title for title in before if title != "Base musique"]


def test_deletion_does_not_reset_the_sort_order(db_session, request_stub):
    deleted = db_session.query(Project).filter(Project.title == "Corpus radio").one()
    db_session.query(TagProject).filter(TagProject.project_id == deleted.id).delete()
    db_session.commit()

    delete_project_crud(db_session, deleted.id)

    assert _titles(
        db_session, request_stub, sort_order=ProjectSortOrder.OLDEST_FIRST
    ) == ["Archive photo", "corpus TV", "Base musique"]


# --------------------------------------------------------------------------- #
# J. Refresh                                                                   #
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "sort_order",
    [
        ProjectSortOrder.NEWEST_FIRST,
        ProjectSortOrder.OLDEST_FIRST,
        ProjectSortOrder.TITLE_ASC,
        ProjectSortOrder.TITLE_DESC,
    ],
)
def test_successive_reads_are_identical(db_session, request_stub, sort_order):
    reads = [_titles(db_session, request_stub, sort_order=sort_order) for _ in range(3)]

    assert all(read == reads[0] for read in reads)


def test_refresh_after_creation_keeps_the_selected_order(db_session, request_stub):
    before = _titles(db_session, request_stub, sort_order=ProjectSortOrder.TITLE_DESC)
    db_session.add(_project("Zoom", "nouveau", created_at=NOW))
    db_session.commit()

    after = _titles(db_session, request_stub, sort_order=ProjectSortOrder.TITLE_DESC)

    assert after == ["Zoom"] + before
