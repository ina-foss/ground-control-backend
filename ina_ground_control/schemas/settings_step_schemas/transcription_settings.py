"""Pydantic model defining the settings of a TRANSCRIPTION step."""

from ina_ground_control.schemas.settings_step_schemas.segmentation_settings import (
    SegmentationSettings,
)


class TranscriptionSettings(SegmentationSettings):
    """Settings for the Transcription step (same parameters as a SEGMENTATION step)."""
