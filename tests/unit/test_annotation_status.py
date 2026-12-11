"""Tests for changing an annotation's status and its impact on the task status."""

# pylint: disable=redefined-outer-name
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from ina_ground_control.constants.enums import AnnotationType, Status
from ina_ground_control.exception.exceptions import GroundControlException
from ina_ground_control.models import Base
from ina_ground_control.models.annotation_model import Annotation
from ina_ground_control.models.annotation_task_association import (
    AnnotationTask,
    InOutEnum,
)
from ina_ground_control.models.project_model import Project
from ina_ground_control.models.step_model import Step
from ina_ground_control.models.task_model import Task
from ina_ground_control.routers.annotations import update_annotation_status
from ina_ground_control.schemas.annotation_schemas import AnnotationStatusUpdate
from ina_ground_control.services.annotation_service import (
    update_annotation_status_crud,
)


@pytest.fixture()
def db() -> Session:
    """A fresh in-memory database per test."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _task(
    db: Session,
    redundancy: int,
    statuses: list[Status],
    direction: InOutEnum = InOutEnum.OUT,
) -> Task:
    """Create a task with ``redundancy`` and one annotation per status."""
    project = Project(
        title="Project",
        description="",
        status=Status.IN_PROGRESS,
        is_published=True,
        empty_annotations=False,
        allow_skip=False,
    )
    db.add(project)
    db.flush()
    step = Step(
        title="Step",
        annotation_type=AnnotationType.SEGMENTATION,
        status=Status.IN_PROGRESS,
        project_id=project.id,
        redundancy=redundancy,
    )
    db.add(step)
    db.flush()
    task = Task(
        name="Task",
        status=Status.IN_PROGRESS,
        redundancy=redundancy,
        step_id=step.id,
    )
    db.add(task)
    db.flush()
    for index, status in enumerate(statuses):
        annotation = Annotation(
            user_email=f"user{index}@ina.fr", annotation_status=status, version=1
        )
        db.add(annotation)
        db.flush()
        db.add(
            AnnotationTask(
                annotation_id=annotation.id, task_id=task.id, direction=direction
            )
        )
    db.commit()
    db.refresh(task)
    return task


def _change(db: Session, annotation: Annotation, status: Status) -> Annotation:
    """Call the route function directly."""
    return update_annotation_status(
        annotation.id, AnnotationStatusUpdate(status=status), db
    )


def test_redundancy_1_done_sets_task_done_then_back_in_progress(db: Session):
    task = _task(db, redundancy=1, statuses=[Status.IN_PROGRESS])
    annotation = task.annotations[0]

    _change(db, annotation, Status.DONE)
    db.refresh(task)
    assert task.status == Status.DONE

    _change(db, annotation, Status.IN_PROGRESS)
    db.refresh(task)
    assert task.status == Status.IN_PROGRESS


def test_redundancy_2_needs_two_done_annotations(db: Session):
    task = _task(db, redundancy=2, statuses=[Status.IN_PROGRESS, Status.IN_PROGRESS])
    first, second = task.annotations

    _change(db, first, Status.DONE)
    db.refresh(task)
    assert task.status == Status.IN_PROGRESS

    _change(db, second, Status.DONE)
    db.refresh(task)
    assert task.status == Status.DONE

    _change(db, first, Status.IN_PROGRESS)
    db.refresh(task)
    assert task.status == Status.IN_PROGRESS


def test_service_tracks_previous_status_and_validation_date(db: Session):
    task = _task(db, redundancy=1, statuses=[Status.IN_PROGRESS])
    annotation_id = task.annotations[0].id

    annotation = update_annotation_status_crud(db, annotation_id, Status.DONE)
    assert annotation.annotation_status == Status.DONE
    assert annotation.previous_status == Status.IN_PROGRESS
    assert annotation.validated_at is not None

    annotation = update_annotation_status_crud(db, annotation_id, Status.IN_PROGRESS)
    assert annotation.annotation_status == Status.IN_PROGRESS
    assert annotation.previous_status == Status.DONE
    assert annotation.validated_at is None


def test_service_same_status_is_a_no_op(db: Session):
    task = _task(db, redundancy=1, statuses=[Status.DONE])
    annotation = update_annotation_status_crud(db, task.annotations[0].id, Status.DONE)
    assert annotation.annotation_status == Status.DONE
    assert annotation.previous_status is None


def test_in_annotation_is_rejected_and_left_untouched(db: Session):
    task = _task(
        db, redundancy=1, statuses=[Status.IN_PROGRESS], direction=InOutEnum.IN
    )
    # ``task.annotations`` only lists the OUT annotations.
    annotation = db.query(Annotation).one()

    with pytest.raises(GroundControlException):
        _change(db, annotation, Status.DONE)

    db.refresh(annotation)
    db.refresh(task)
    assert annotation.annotation_status == Status.IN_PROGRESS
    assert task.status == Status.IN_PROGRESS


def test_service_unknown_annotation_raises(db: Session):
    with pytest.raises(GroundControlException):
        update_annotation_status_crud(db, 9999, Status.DONE)


@pytest.mark.parametrize("status", [Status.SKIPPED, Status.PENDING, "unknown"])
def test_payload_only_accepts_in_progress_or_done(status):
    with pytest.raises(ValidationError):
        AnnotationStatusUpdate(status=status)
