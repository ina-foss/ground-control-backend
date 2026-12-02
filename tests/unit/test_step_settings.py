"""Unit tests for typed step settings (creation, update and backward compat)."""

# pylint: disable=redefined-outer-name
import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from ina_ground_control.constants.enums import AnnotationType, LaunchMode, SpanMode
from ina_ground_control.exception.exceptions import GroundControlException
from ina_ground_control.models import Base
from ina_ground_control.models.step_model import Step
from ina_ground_control.schemas.step_schemas import StepCreate
from ina_ground_control.services.step_service import (
    create_step_crud,
    get_step_by_id,
    update_step_settings_crud,
)


@pytest.fixture()
def db_session():
    """Fresh in-memory SQLite session per test for isolation."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    session = session_factory()
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _step_payload(annotation_type: AnnotationType, **overrides) -> dict:
    payload = {
        "title": "a step",
        "description": "",
        "annotation_type": annotation_type,
        "status": "draft",
        "pinned_at": None,
        "project_id": 1,
    }
    payload.update(overrides)
    return payload


def test_create_span_without_settings_uses_defaults(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    assert step.settings["mode"] == SpanMode.MONO.value
    assert step.settings["comments"] == {"value": True, "is_visible": True}
    assert step.settings["display"]["value"]["span"]["value"] is True
    assert (
        step.settings["synchronization"]["value"]["launch_mode"]["value"]
        == LaunchMode.CTRL_CLICK.value
    )


def test_create_span_with_partial_settings_completes_defaults(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN, settings={"mode": "multi"})),
        db_session,
    )

    # Provided value is kept ...
    assert step.settings["mode"] == "multi"
    # ... and every missing field is filled with the SPAN defaults.
    assert step.settings["display"]["value"]["tc_bloc"]["value"] is True
    assert step.settings["synchronization"]["value"]["before_word"]["value"] == 2
    assert step.settings["comments"] == {"value": True, "is_visible": True}


def test_create_video_segmentation_defaults(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.VIDEO_SEGMENTATION)), db_session
    )

    assert step.settings["display"]["value"]["tc_bloc"]["value"] is True
    assert step.settings["display"]["value"]["segment_number"]["value"] is False
    assert step.settings["display"]["value"]["is_latest_timecodes"]["value"] is False
    assert "synchronization" in step.settings


@pytest.mark.parametrize(
    "annotation_type", [AnnotationType.AUTO_SUMMARY, AnnotationType.TRANSCRIPTION]
)
def test_create_step_has_segmentation_settings(
    db_session: Session, annotation_type: AnnotationType
):
    step = create_step_crud(StepCreate(**_step_payload(annotation_type)), db_session)
    segmentation = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SEGMENTATION)), db_session
    )

    # Auto summary and transcription expose the same settings as a segmentation.
    assert step.settings == segmentation.settings
    assert step.settings["display"]["value"]["control_panel"]["value"] is True
    assert step.settings["comments"] == {"value": True, "is_visible": True}


def test_update_step_settings(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    updated = update_step_settings_crud(
        db_session, step.id, {"mode": "multi", "comments": False}
    )

    assert updated.settings["mode"] == "multi"
    assert updated.settings["comments"] == {"value": False, "is_visible": True}
    # Untouched fields are still completed with the defaults.
    assert updated.settings["display"]["value"]["span"]["value"] is True


def test_update_step_settings_rejects_invalid_value(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    with pytest.raises(ValidationError):
        update_step_settings_crud(db_session, step.id, {"mode": "not-a-mode"})


def test_update_step_settings_rejects_unknown_key(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    with pytest.raises(ValidationError):
        update_step_settings_crud(db_session, step.id, {"unknown_field": True})


def test_update_settings_on_missing_step_raises(db_session: Session):
    with pytest.raises(GroundControlException):
        update_step_settings_crud(db_session, 9999, {"mode": "mono"})


def test_read_legacy_step_with_incomplete_settings(db_session: Session):
    """Old steps persisted with a null/partial settings blob must stay readable."""
    legacy = Step(
        title="legacy",
        description="",
        annotation_type=AnnotationType.SPAN,
        status="draft",
        project_id=1,
        settings=None,
    )
    db_session.add(legacy)
    db_session.commit()
    db_session.refresh(legacy)

    fetched = get_step_by_id(db_session, legacy.id)
    assert fetched.settings is None

    # And its settings can be repaired/normalized through the update route.
    repaired = update_step_settings_crud(db_session, legacy.id, {})
    assert repaired.settings["display"]["value"]["span"]["value"] is True


def test_every_display_sync_param_is_a_value_visibility_pair(
    db_session: Session,
):
    """Each display / synchronization parameter is persisted as {value, is_visible}."""
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    params = [
        *step.settings["display"]["value"].values(),
        *step.settings["synchronization"]["value"].values(),
    ]
    # 6 display (control_panel included for SPAN) + 6 synchronization parameters
    assert len(params) == 12
    for param in params:
        assert set(param) == {"value", "is_visible"}
        assert param["is_visible"] is True


def test_settings_accept_explicit_visibility(db_session: Session):
    step = create_step_crud(
        StepCreate(
            **_step_payload(
                AnnotationType.SPAN,
                settings={
                    "synchronization": {
                        "before_word": {"value": 5},
                        "after_word": {"value": 4, "is_visible": True},
                    },
                },
            )
        ),
        db_session,
    )

    assert step.settings["synchronization"]["value"]["before_word"] == {
        "value": 5,
        "is_visible": True,
    }
    assert step.settings["synchronization"]["value"]["after_word"] == {
        "value": 4,
        "is_visible": True,
    }


def test_hidden_param_has_no_value(db_session: Session):
    """A parameter with is_visible false drops its value, even if one is sent."""
    step = create_step_crud(
        StepCreate(
            **_step_payload(
                AnnotationType.SPAN,
                settings={
                    "display": {
                        "span": {"is_visible": False},
                        "tc_bloc": {"value": True, "is_visible": False},
                    },
                },
            )
        ),
        db_session,
    )

    display = step.settings["display"]["value"]
    assert display["span"] == {"value": None, "is_visible": False}
    assert display["tc_bloc"] == {"value": None, "is_visible": False}
    # Siblings keep their defaults.
    assert display["tc_segment"] == {"value": False, "is_visible": True}


def test_visible_param_requires_a_value(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    with pytest.raises(ValidationError):
        update_step_settings_crud(
            db_session, step.id, {"display": {"span": {"is_visible": True}}}
        )

    with pytest.raises(ValidationError):
        update_step_settings_crud(
            db_session, step.id, {"display": {"span": {"value": None}}}
        )


def test_hidden_settings_survive_a_round_trip(db_session: Session):
    """Persisted {"is_visible": false} settings are re-validated as is."""
    step = create_step_crud(
        StepCreate(
            **_step_payload(
                AnnotationType.SPAN,
                settings={
                    "display": {"is_visible": False},
                    "synchronization": {
                        "value": {"loop_segment": {"is_visible": False}}
                    },
                },
            )
        ),
        db_session,
    )

    repaired = update_step_settings_crud(db_session, step.id, step.settings)
    assert repaired.settings == step.settings


def test_legacy_scalar_settings_are_coerced(db_session: Session):
    """A payload using the former flat shape is upgraded, not rejected."""
    updated = update_step_settings_crud(
        db_session,
        create_step_crud(
            StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
        ).id,
        {"comments": False, "display": {"span": False}},
    )

    assert updated.settings["comments"] == {"value": False, "is_visible": True}
    assert updated.settings["display"]["value"]["span"] == {
        "value": False,
        "is_visible": True,
    }


def test_settings_reject_invalid_value_inside_a_pair(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    with pytest.raises(ValidationError):
        update_step_settings_crud(
            db_session, step.id, {"synchronization": {"launch_mode": {"value": "nope"}}}
        )

    with pytest.raises(ValidationError):
        update_step_settings_crud(
            db_session, step.id, {"display": {"span": {"value": True, "unknown": 1}}}
        )


def test_display_and_sync_groups_are_value_visibility_pairs(db_session: Session):
    """The display and synchronization groups carry their own visibility."""
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    for group in ("display", "synchronization"):
        assert set(step.settings[group]) == {"value", "is_visible"}
        assert step.settings[group]["is_visible"] is True


def test_hidden_group_has_no_value(db_session: Session):
    step = create_step_crud(
        StepCreate(
            **_step_payload(
                AnnotationType.SPAN,
                settings={
                    "display": {"is_visible": False},
                    "synchronization": {
                        "value": {"before_word": {"value": 5}},
                        "is_visible": False,
                    },
                },
            )
        ),
        db_session,
    )

    assert step.settings["display"] == {"value": None, "is_visible": False}
    assert step.settings["synchronization"] == {"value": None, "is_visible": False}


def test_group_rejects_unknown_param(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    with pytest.raises(ValidationError):
        update_step_settings_crud(
            db_session, step.id, {"display": {"value": {"unknown": True}}}
        )

    with pytest.raises(ValidationError):
        update_step_settings_crud(db_session, step.id, {"display": {"unknown": True}})


def test_comments_accepts_value_visibility_shape(db_session: Session):
    """Comments is a {value, is_visible} parameter like the display / sync ones."""
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    updated = update_step_settings_crud(
        db_session, step.id, {"comments": {"value": False, "is_visible": True}}
    )

    assert updated.settings["comments"] == {"value": False, "is_visible": True}


def test_span_control_panel_is_a_display_setting(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN)), db_session
    )

    assert "control_panel" not in step.settings
    assert step.settings["display"]["value"]["control_panel"] == {
        "value": True,
        "is_visible": True,
    }

    updated = update_step_settings_crud(
        db_session,
        step.id,
        {"display": {"value": {"control_panel": {"is_visible": False}}}},
    )
    assert updated.settings["display"]["value"]["control_panel"] == {
        "value": None,
        "is_visible": False,
    }


@pytest.mark.parametrize(
    "settings, expected",
    [
        # root flag only
        ({"control_panel": False}, {"value": False, "is_visible": True}),
        # root flag next to a {value, is_visible} display group
        (
            {"control_panel": False, "display": {"value": {"span": True}}},
            {"value": False, "is_visible": True},
        ),
        # root flag next to a legacy flat display mapping
        (
            {"control_panel": False, "display": {"span": True}},
            {"value": False, "is_visible": True},
        ),
        # the display value wins over the legacy root flag
        (
            {
                "control_panel": False,
                "display": {"value": {"control_panel": {"value": True}}},
            },
            {"value": True, "is_visible": True},
        ),
    ],
)
def test_span_legacy_root_control_panel_is_moved_to_display(
    db_session: Session, settings: dict, expected: dict
):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SPAN, settings=settings)),
        db_session,
    )

    assert "control_panel" not in step.settings
    assert step.settings["display"]["value"]["control_panel"] == expected


def test_span_legacy_root_control_panel_with_hidden_display(db_session: Session):
    step = create_step_crud(
        StepCreate(
            **_step_payload(
                AnnotationType.SPAN,
                settings={"control_panel": True, "display": {"is_visible": False}},
            )
        ),
        db_session,
    )

    assert "control_panel" not in step.settings
    assert step.settings["display"] == {"value": None, "is_visible": False}


def test_segmentation_control_panel_is_a_display_setting(db_session: Session):
    step = create_step_crud(
        StepCreate(**_step_payload(AnnotationType.SEGMENTATION)), db_session
    )

    assert "control_panel" not in step.settings
    display = step.settings["display"]["value"]
    assert display["control_panel"] == {"value": True, "is_visible": True}
    assert display["tc_bloc"] == {"value": True, "is_visible": True}
    assert display["tc_segment"] == {"value": False, "is_visible": True}
    assert display["segment_number"] == {"value": False, "is_visible": True}


def test_segmentation_legacy_root_control_panel_is_moved_to_display(
    db_session: Session,
):
    step = create_step_crud(
        StepCreate(
            **_step_payload(
                AnnotationType.SEGMENTATION, settings={"control_panel": False}
            )
        ),
        db_session,
    )

    assert "control_panel" not in step.settings
    assert step.settings["display"]["value"]["control_panel"] == {
        "value": False,
        "is_visible": True,
    }


def test_video_segmentation_control_panel_is_a_display_setting(db_session: Session):
    step = create_step_crud(
        StepCreate(
            **_step_payload(
                AnnotationType.VIDEO_SEGMENTATION,
                settings={"control_panel": False, "quick_create": True},
            )
        ),
        db_session,
    )

    # the legacy root flag is moved to the display group, quick_create stays at the root
    assert "control_panel" not in step.settings
    assert step.settings["display"]["value"]["control_panel"] == {
        "value": False,
        "is_visible": True,
    }
    assert step.settings["quick_create"] is True


def test_hidden_comments_have_no_value(db_session: Session):
    step = create_step_crud(
        StepCreate(
            **_step_payload(
                AnnotationType.SPAN,
                settings={"comments": {"value": True, "is_visible": False}},
            )
        ),
        db_session,
    )

    assert step.settings["comments"] == {"value": None, "is_visible": False}
