"""Pydantic model defining the settings of a VIDEO_SEGMENTATION step."""

from pydantic import Field

from ina_ground_control.schemas.settings_step_schemas.common_settings import (
    DisplayableStepSettings,
    DisplaySettings,
    DisplaySettingsGroup,
)


class VideoSegmentationSettings(DisplayableStepSettings):
    """Settings of a VIDEO_SEGMENTATION step."""

    display: DisplaySettingsGroup = Field(
        default_factory=lambda: DisplaySettingsGroup(
            value=DisplaySettings(
                tc_bloc=True,
                tc_segment=False,
                segment_number=False,
            )
        )
    )
    quick_create: bool = Field(
        default=False,
        description="Allow to create segment without automatically opening its modal",
    )
    control_panel: bool = Field(
        default=True,
        description="Whether the video segmentation control panel is shown in the task view.",
    )
