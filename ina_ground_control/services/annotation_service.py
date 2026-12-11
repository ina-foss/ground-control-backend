"""
Service related to annotation objects.

Functions:
- create_annotation_crud
- get_annotations_by_task_id_crud
- get_annotations_by_id_crud
- udpate_annotation_result_crud
- finish_annotation_crud
- update_annotation_status_crud
"""

from datetime import datetime
from typing import Any, Dict, Optional

from sqlalchemy import and_
from sqlalchemy.orm import Session
from sqlalchemy.sql.expression import func

from ina_ground_control import logger
from ina_ground_control.constants.enums import Status
from ina_ground_control.exception.exceptions import ErrorCode, GroundControlException
from ina_ground_control.models.annotation_model import Annotation
from ina_ground_control.models.annotation_task_association import (
    AnnotationTask,
    InOutEnum,
)
from ina_ground_control.models.step_model import Step
from ina_ground_control.models.task_model import Task
from ina_ground_control.schemas.annotation_schemas import AnnotationFullCreate

ERROR_MESSAGE_FAILED_ANNOTATION = "Failed to retrieve annotation with id: %s"


def create_annotation_crud(db: Session, data: AnnotationFullCreate):
    """
    Allow to create an annotation object and save it in the database.

    Parameters:
    db (Session): Session object which contains connection information.
    annotation (AnnotationCreate): Pydantic schema which contains all information.

    Returns:
    Annotation: The newly created Annotation object.
    """
    # Take all the attributes of AnnotationCreate schemas
    # to create a sqlalchemy model
    anno_db = Annotation(**data.annotation.model_dump())
    db.add(anno_db)
    db.flush()
    association_data = data.association.model_dump()
    association_data["annotation_id"] = anno_db.id
    association_db = AnnotationTask(**association_data)
    db.add(association_db)
    db.commit()
    db.refresh(anno_db)
    return anno_db


def delete_annotation_crud(db: Session, annotation_id: int):
    """
    Delete an annotation from the database.

    Args:
        db (Session): The database session used for querying.
        annotation_id (int): The unique identifier of the annotation to delete.

    Returns:
        Annotation: The deleted Annotation object if it exists.

    Raises:
        GroundControlException: If the annotation is not found in the database.
    """
    annotation = db.query(Annotation).filter(Annotation.id == annotation_id).first()

    if annotation is None:
        logger.error(ERROR_MESSAGE_FAILED_ANNOTATION, annotation_id)
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND, resource="Annotation", id=annotation_id
        )

    db.delete(annotation)
    db.commit()
    return annotation


def get_annotations_by_id_crud(db: Session, annotation_id: int):
    """
    Retrieve the annotation corresponding to the annotation_id parameter.

    Parameters:
    db (Session): Session object which contains connection information.
    annotation_id (int): Integer that corresponds to the annotation ID.

    Returns:
    Annotation: The Annotation model that matches the id or None.
    """
    annotation = db.query(Annotation).filter(Annotation.id == annotation_id).first()
    if annotation is None:
        logger.error(ERROR_MESSAGE_FAILED_ANNOTATION, annotation_id)
        raise GroundControlException(
            ErrorCode.RESOURCE_NOT_FOUND, resource="Annotation", id=annotation_id
        )
    return annotation


def get_annotations_by_task_id_crud(
    db: Session,
    task_id: int,
    user_email: str | None,
    direction: InOutEnum,
    status: Status | list[Status] | None = None,
) -> list[Annotation]:
    """
    Return all the annotation objects whose attribute "task_id" matches the argument.

    Parameters:
    db (Session): Session object which contains connection information.
    task_id (int): Integer that identifies the task which may contain several annotations.

    Returns:
    List[Annotation]: A list of Annotation objects that match the task_id.
    """

    query = (
        db.query(Annotation)
        .join(AnnotationTask, Annotation.id == AnnotationTask.annotation_id)
        .filter(
            AnnotationTask.task_id == task_id, AnnotationTask.direction == direction
        )
    )

    if user_email is not None and user_email != "" and direction != InOutEnum.IN:
        query = query.filter(Annotation.user_email == user_email)
    if status is not None:
        if isinstance(status, list):
            query = query.filter(Annotation.annotation_status.in_(status))
        else:
            query = query.filter(Annotation.annotation_status == status)

    return query.all()


def udpate_annotation_result_crud(
    db: Session, result: Dict[str, Any], annotation_id: int
) -> Annotation:
    """
    Edit the attribute "result" of the annotation object that matches the ID.

    Parameters:
    db (Session): Session object which contains connection information.
    result (Dict[str, Any]): JSON object containing the original task data + the segmentation information.
    annotation_id (int): Integer that corresponds to the annotation ID.

    Return:
    Annotation: The updated Annotation object.
    """
    db_annotation = get_annotations_by_id_crud(db, annotation_id)
    db_annotation.result = result
    db_annotation.updated_at = func.now()
    db.commit()
    db.refresh(db_annotation)
    return db_annotation


def skip_annotation_crud(
    db: Session, annotation_id: int, skipped_by: str
) -> Annotation:
    """
    If the project configuration authorizes it, change the status of the annotation object to `skipped`.

    Parameters
    ----------
    db : Session
        SQLAlchemy session object.
    annotation_id : int
        ID of the annotation to skip.

    Returns
    -------
    Annotation
        The updated Annotation object.

    Raises
    ------
    GroundControlException
        If annotation or task not found, skipping not allowed, or DB error occurs.
    """
    try:
        db_annotation = get_annotations_by_id_crud(db, annotation_id)
        if not db_annotation:
            raise GroundControlException(
                ErrorCode.RESOURCE_NOT_FOUND,
                resource="annotation",
                id=annotation_id,
            )

        if db_annotation.annotation_status == Status.SKIPPED:
            logger.info("Annotation %d is already skipped", annotation_id)
            raise GroundControlException(
                ErrorCode.GENERIC_OPERATION_FAILED,
                action="skip",
                resource="annotation (already skipped)",
                id=annotation_id,
            )

        task = db_annotation.task[0]
        if task.step.project.allow_skip is False:
            logger.warning(
                "Skipping not allowed for project (annotation_id=%s)", annotation_id
            )
            raise GroundControlException(
                ErrorCode.GENERIC_CLIENT_ERROR,
                details="Skipping annotation is not allowed because 'allow_skip' is set to False in the project configuration",
            )
        task.previous_status = task.status
        task.status = Status.SKIPPED
        task.updated_at = func.now()
        if task.annotations:
            for annotation in task.annotations:
                annotation.previous_status = annotation.annotation_status
                annotation.annotation_status = Status.SKIPPED
                db_annotation.skipped_by = skipped_by
                annotation.updated_at = func.now()
        db.commit()
        db.refresh(db_annotation)

        logger.info("Annotation %d successfully skipped", annotation_id)
        return db_annotation

    except GroundControlException:
        raise

    except Exception as e:
        db.rollback()
        logger.exception("Unexpected error while skipping annotation %d", annotation_id)
        raise GroundControlException(
            ErrorCode.GENERIC_OPERATION_FAILED,
            action="skip",
            resource="annotation",
            id=annotation_id,
        ) from e


def finish_annotation_crud(
    db: Session, result: Dict[str, Any], annotation_id: int
) -> Annotation:
    db_annotation = get_annotations_by_id_crud(db, annotation_id)
    db_annotation.result = result
    db_annotation.annotation_status = Status.DONE
    db_annotation.validated_at = func.now()
    db_annotation.updated_at = func.now()
    db.commit()
    db.refresh(db_annotation)
    return db_annotation


def get_out_task_id(db: Session, annotation_id: int) -> Optional[int]:
    """
    Return the ID of the task the annotation is the ``OUT`` annotation of.

    An annotation belongs to a single task.

    Parameters:
    db (Session): Session object which contains connection information.
    annotation_id (int): Integer that corresponds to the annotation ID.

    Returns:
    Optional[int]: The task ID, ``None`` if the annotation is not an ``OUT``
        annotation.
    """
    return (
        db.query(AnnotationTask.task_id)
        .filter(
            AnnotationTask.annotation_id == annotation_id,
            AnnotationTask.direction == InOutEnum.OUT,
        )
        .scalar()
    )


def update_annotation_status_crud(
    db: Session, annotation_id: int, status: Status
) -> Annotation:
    """
    Change the status of the annotation that matches the ID.

    The former status is kept in ``previous_status``. Moving to ``DONE`` stamps
    ``validated_at``; moving away from ``DONE`` clears it. Setting the current
    status again changes nothing.

    Only an ``OUT`` annotation (the result of a task) can be changed; an ``IN``
    annotation is the input data of a task.

    The status of the related task is not recalculated here: the caller must
    call ``recalculate_task_status`` on :func:`get_out_task_id` (the task
    service depends on this module).

    Parameters:
    db (Session): Session object which contains connection information.
    annotation_id (int): Integer that corresponds to the annotation ID.
    status (Status): The new status of the annotation.

    Returns:
    Annotation: The updated Annotation object.

    Raises:
    GroundControlException: If the annotation does not exist or is not an
        ``OUT`` annotation.
    """
    db_annotation = get_annotations_by_id_crud(db, annotation_id)
    if get_out_task_id(db, annotation_id) is None:
        logger.warning(
            "Annotation %d is not an output annotation: status not changed",
            annotation_id,
        )
        raise GroundControlException(
            ErrorCode.GENERIC_CLIENT_ERROR,
            details="Only an annotation with direction 'out' can change status",
        )
    if db_annotation.annotation_status == status:
        logger.info("Annotation %d is already %s", annotation_id, status.value)
        return db_annotation

    db_annotation.previous_status = db_annotation.annotation_status
    db_annotation.annotation_status = status
    db_annotation.validated_at = func.now() if status == Status.DONE else None
    db_annotation.updated_at = func.now()
    db.commit()
    db.refresh(db_annotation)
    logger.info(
        "Annotation %d status: %s -> %s",
        annotation_id,
        db_annotation.previous_status.value,
        status.value,
    )
    return db_annotation


def get_all_annotations_crud(
    db: Session,
    user_email: Optional[str] = None,
    status: Optional[Status] = None,
    project_id: Optional[int] = None,
    step_id: Optional[int] = None,
    start_created_at: Optional[datetime] = None,
    end_created_at: Optional[datetime] = None,
    start_updated_at: Optional[datetime] = None,
    end_updated_at: Optional[datetime] = None,
    start_validated_at: Optional[datetime] = None,
    end_validated_at: Optional[datetime] = None,
    skip: int = 0,
    limit: int = 100,
):
    """
    Returns annotations filtered according to the provided parameters.
    If no parameters are given, all annotations are returned.

    Parameters:
    db (Session): The database session used for querying.
    skip (int): The number of records to skip for pagination. Default is 0.
    limit (int): The maximum number of records to return. Default is 100.

    Returns:
    List[Annotation]: A list of Annotation objects.
    """
    query = db.query(Annotation)

    if step_id or project_id:
        query = query.join(
            AnnotationTask, Annotation.id == AnnotationTask.annotation_id
        )
        query = query.join(Task, Task.id == AnnotationTask.task_id)
        query = query.join(Step, Step.id == Task.step_id)

    filters = []

    if user_email:
        filters.append(Annotation.user_email == user_email)
    if status:
        filters.append(Annotation.annotation_status == status)

    if step_id:
        filters.append(Step.id == step_id)
    if project_id:
        filters.append(Step.project_id == project_id)

    if start_created_at and end_created_at:
        filters.append(Annotation.created_at.between(start_created_at, end_created_at))
    elif start_created_at:
        filters.append(Annotation.created_at >= start_created_at)
    elif end_created_at:
        filters.append(Annotation.created_at <= end_created_at)

    if start_updated_at and end_updated_at:
        filters.append(Annotation.updated_at.between(start_updated_at, end_updated_at))
    elif start_updated_at:
        filters.append(Annotation.updated_at >= start_updated_at)
    elif end_updated_at:
        filters.append(Annotation.updated_at <= end_updated_at)

    if start_validated_at and end_validated_at:
        filters.append(
            Annotation.validated_at.between(start_validated_at, end_validated_at)
        )
    elif start_validated_at:
        filters.append(Annotation.validated_at >= start_validated_at)
    elif end_validated_at:
        filters.append(Annotation.validated_at <= end_validated_at)

    if filters:
        query = query.filter(and_(*filters))

    return query.offset(skip).limit(limit).all()
