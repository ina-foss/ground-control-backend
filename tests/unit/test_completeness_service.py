"""Unit tests for the pure completeness formulas (IAGC-938, plan §6.1/§7)."""

import pytest

from ina_ground_control.services.completeness_service import (
    compute_project_completeness,
    compute_step_completeness,
    compute_task_completeness,
)


@pytest.mark.parametrize(
    "done_count, redundancy, expected",
    [
        (0, 1, 0.0),
        (1, 1, 1.0),
        (1, 3, 1 / 3),
        (2, 3, 2 / 3),
        (5, 3, 1.0),  # more DONE annotations than redundancy: capped at 1
        (2, 0, 0.0),  # misconfigured task: no division by zero
    ],
)
def test_compute_task_completeness(done_count, redundancy, expected):
    assert compute_task_completeness(done_count, redundancy) == pytest.approx(expected)


def test_compute_step_completeness_empty_step():
    """A step with no active task is 0% complete, not NaN."""
    assert compute_step_completeness([]) == 0.0


def test_compute_step_completeness_averages_active_tasks():
    assert compute_step_completeness([1 / 3, 1.0]) == pytest.approx((1 / 3 + 1) / 2)


def test_compute_project_completeness_empty_project():
    """A project with no active task anywhere is 0% complete, not NaN."""
    assert compute_project_completeness([]) == 0.0


def test_compute_project_completeness_weighted_by_active_tasks():
    # step A: 100% complete but only 1 active task; step B: 0% complete, 3 active tasks
    assert compute_project_completeness([(1.0, 1), (0.0, 3)]) == pytest.approx(0.25)


def test_compute_project_completeness_ignores_steps_without_active_tasks():
    # a step with 0 active tasks contributes no weight, even if "complete"
    assert compute_project_completeness([(1.0, 0), (0.5, 2)]) == pytest.approx(0.5)
