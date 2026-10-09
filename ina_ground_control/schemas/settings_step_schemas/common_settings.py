"""Base and common Pydantic models shared by every typed step settings model."""

from typing import Any, get_args

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from ina_ground_control.constants.enums import LaunchMode


class Setting(BaseModel):
    """Base of every configurable parameter: a value and its UI visibility.

    Each display, synchronization and comment parameter - and the display and
    synchronization groups themselves - is exposed with the same shape, so the
    front-end reads, writes and hides any of them through a single uniform
    contract::

        {"value": true, "is_visible": false}

    A hidden setting has no value: whatever value is sent is discarded and it
    is serialized as ``{"value": null, "is_visible": false}``. A visible setting requires one.

    A bare value is also accepted and coerced to ``{"value": <value>}`` with
    the default visibility, so settings persisted before this change - and
    partial payloads sent by older clients - stay valid without a migration.
    """

    model_config = ConfigDict(extra="forbid")

    value: Any = None
    is_visible: bool = True

    @model_validator(mode="before")
    @classmethod
    def _coerce_bare_value(cls, data: Any) -> Any:
        """Accept a raw value (legacy shape) in place of the full object."""
        if isinstance(data, Setting):
            return data
        # A group of settings (value is itself a model) also accepts its legacy
        # flat mapping, recognized by the absence of ``value``/``is_visible``.
        value_type = cls.model_fields["value"].annotation
        is_group = any(
            isinstance(arg, type) and issubclass(arg, BaseModel)
            for arg in (value_type, *get_args(value_type))
        )
        if isinstance(data, dict) and (
            not is_group or data.keys() & {"value", "is_visible"}
        ):
            return data
        return {"value": data}

    @model_validator(mode="after")
    def _drop_value_when_hidden(self) -> "Setting":
        """A hidden setting has no value; a visible one requires it."""
        if not self.is_visible:
            self.value = None
        elif self.value is None:
            raise ValueError("value is required when is_visible is true")
        return self


class BoolSetting(Setting):
    value: bool | None = None


class IntSetting(Setting):
    value: int | None = None


class LaunchModeSetting(Setting):
    value: LaunchMode | None = None


class DisplaySettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    span: BoolSetting = Field(default_factory=lambda: BoolSetting(value=True))
    tc_bloc: BoolSetting = Field(default_factory=lambda: BoolSetting(value=True))
    tc_segment: BoolSetting = Field(default_factory=lambda: BoolSetting(value=False))
    segment_number: BoolSetting = Field(
        default_factory=lambda: BoolSetting(value=False)
    )
    is_latest_timecodes: BoolSetting = Field(
        default_factory=lambda: BoolSetting(value=False)
    )


class SynchronizationSettings(BaseModel):
    """Player / transcription synchronization parameters of a step."""

    model_config = ConfigDict(extra="forbid")

    player_to_transcription: BoolSetting = Field(
        default_factory=lambda: BoolSetting(value=True)
    )
    transcription_to_player: BoolSetting = Field(
        default_factory=lambda: BoolSetting(value=True)
    )
    loop_segment: BoolSetting = Field(default_factory=lambda: BoolSetting(value=False))
    launch_mode: LaunchModeSetting = Field(
        default_factory=lambda: LaunchModeSetting(value=LaunchMode.CTRL_CLICK)
    )
    before_word: IntSetting = Field(default_factory=lambda: IntSetting(value=2))
    after_word: IntSetting = Field(default_factory=lambda: IntSetting(value=2))


class DisplaySettingsGroup(Setting):
    is_visible: bool = True
    value: DisplaySettings | None = Field(default_factory=DisplaySettings)


class SynchronizationSettingsGroup(Setting):
    is_visible: bool = True
    value: SynchronizationSettings | None = Field(
        default_factory=SynchronizationSettings
    )


class BaseStepSettings(BaseModel):
    """Common base class shared by every typed step settings model.

    It intentionally carries no field so step types without display or
    synchronization options (e.g. AUTO_SUMMARY) can inherit from it directly.
    Unknown keys are rejected to keep a settings JSON always compatible with
    the step type.
    """

    model_config = ConfigDict(extra="forbid")


class DisplayableStepSettings(BaseStepSettings):
    """Base settings for step types exposing display / synchronization / comments."""

    display: DisplaySettingsGroup = Field(default_factory=DisplaySettingsGroup)
    synchronization: SynchronizationSettingsGroup = Field(
        default_factory=SynchronizationSettingsGroup
    )
    comments: bool = True

    @field_validator("comments", mode="before")
    @classmethod
    def _unwrap_comments(cls, data: Any) -> Any:
        """Accept the ``{"value", "is_visible"}`` shape some clients still send."""
        if isinstance(data, dict) and "value" in data:
            return data["value"]
        return data
