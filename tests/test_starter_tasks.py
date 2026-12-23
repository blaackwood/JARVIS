from visual_novo.starter_tasks import default_starter_tasks, visible_task_cards


def test_empty_task_board_stays_empty():
    assert default_starter_tasks() == []
    assert visible_task_cards([]) == []


def test_completed_history_contains_only_real_tasks():
    history = [{"t": "Real completed task", "st": 2, "pg": 1.0}]
    assert visible_task_cards(history) == history


def test_live_tasks_are_preserved_without_templates():
    live = [
        {"t": "Research", "st": 0, "pg": 0.0},
        {"t": "Done", "st": 2, "pg": 1.0},
    ]
    assert visible_task_cards(live) == live


def test_completed_task_history_is_bounded():
    history = [{"t": f"Done {i}", "st": 2, "pg": 1.0} for i in range(10)]
    assert visible_task_cards(history) == history[:8]
