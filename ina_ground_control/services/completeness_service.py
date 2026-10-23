"""
completeness_service.py

Pure functions computing task / step / project completeness (IAGC-938, plan §6.1).
No DB access, no side effect: ``task_service.py`` gathers the raw counts and
calls these to compute the value it attaches to the ``gc.completeness.*`` spans.
"""


def compute_task_completeness(done_count: int, redundancy: int) -> float:
    """``min(done_count / redundancy, 1)``; 0 if redundancy is 0 (misconfigured task)."""
    if redundancy <= 0:
        return 0.0
    return min(done_count / redundancy, 1.0)


def compute_step_completeness(active_task_completenesses: list[float]) -> float:
    """Average completeness of a step's active tasks; 0 if there is none."""
    if not active_task_completenesses:
        return 0.0
    return sum(active_task_completenesses) / len(active_task_completenesses)


def compute_project_completeness(step_completenesses: list[tuple[float, int]]) -> float:
    """Average of step completenesses weighted by their active task count.

    ``step_completenesses`` is a list of ``(completeness, active_task_count)``.
    """
    total_tasks = sum(count for _, count in step_completenesses)
    if total_tasks == 0:
        return 0.0
    return sum(c * count for c, count in step_completenesses) / total_tasks
