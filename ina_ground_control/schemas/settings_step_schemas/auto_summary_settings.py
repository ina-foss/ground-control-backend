"""Pydantic model defining the settings of an AUTO_SUMMARY step."""

from ina_ground_control.schemas.settings_step_schemas.segmentation_settings import (
    SegmentationSettings,
)


class AutoSummarySettings(SegmentationSettings):
    """Settings for the Auto Summary step (same parameters as a SEGMENTATION step)."""
