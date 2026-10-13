"""Pydantic model defining the settings of a SEGMENTATION step."""

from pydantic import Field

from ina_ground_control.schemas.settings_step_schemas.common_settings import (
    DisplayableStepSettings,
    DisplaySettings,
    DisplaySettingsGroup,
)


class SegmentationSettings(DisplayableStepSettings):
    display: DisplaySettingsGroup = Field(
        default_factory=lambda: DisplaySettingsGroup(
            value=DisplaySettings(
                tc_bloc=True,
                tc_segment=False,
                segment_number=False,
            )
        )
    )
    control_panel: bool = Field(
        default=True,
        description="Whether the segmentation control panel is shown in the task view.",
    )
