"""Compatibility helpers for the live task board.

An empty task engine must render an empty board; examples are not user tasks.
"""


def visible_task_cards(tasks: list[dict]) -> list[dict]:
    """Return only real active tasks and a short history of real completions."""
    active = [task for task in tasks if int(task.get("st", 2)) < 2]
    done = [task for task in tasks if int(task.get("st", 2)) == 2][:8]
    return active + done


def default_starter_tasks() -> list[dict]:
    """Backward-compatible empty state; never fabricate task cards."""
    return []
