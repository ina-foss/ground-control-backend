"""Pydantic model defining the settings of a SEGMENTATION step."""

from pydantic import Field

from ina_ground_control.schemas.settings_step_schemas.common_settings import (
    ControlPanelDisplaySettings,
    ControlPanelDisplaySettingsGroup,
    ControlPanelStepSettings,
)


class SegmentationSettings(ControlPanelStepSettings):
    """Settings of a SEGMENTATION step (the control panel is a display parameter)."""

    display: ControlPanelDisplaySettingsGroup = Field(
        default_factory=lambda: ControlPanelDisplaySettingsGroup(
            value=ControlPanelDisplaySettings(
                tc_bloc=True,
                tc_segment=False,
                segment_number=False,
            )
        )
    )
