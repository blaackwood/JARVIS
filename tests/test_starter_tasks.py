from visual_novo.starter_tasks import default_starter_tasks, visible_task_cards


def test_three_original_starter_tasks_are_available():
    tasks = default_starter_tasks()
    assert len(tasks) == 3
    assert [task["t"] for task in tasks] == [
        "Gerar resumo semanal das notícias",
        "Organizar a pasta de downloads",
        "Configurar uma voz feminina para o JARVIS",
    ]
    assert all(task["starter"] for task in tasks)
    assert all(task["st"] == 0 and task["pg"] == 0.0 for task in tasks)


def test_starter_tasks_are_templates_not_running_jobs():
    first = default_starter_tasks()
    second = default_starter_tasks()
    assert all(task.get("starter_prompt") for task in first)
    first[0]["t"] = "changed"
    assert second[0]["t"] == "Gerar resumo semanal das notícias"


def test_completed_history_does_not_hide_default_satellites():
    history = [{"t": "Old task", "st": 2, "pg": 1.0}]
    cards = visible_task_cards(history)
    assert [task["t"] for task in cards] == [
        "Gerar resumo semanal das notícias",
        "Organizar a pasta de downloads",
        "Configurar uma voz feminina para o JARVIS",
    ]


def test_live_tasks_replace_starter_satellites_until_no_active_work():
    live = [{"t": "Research", "st": 0, "pg": 0.0}, {"t": "Done", "st": 2, "pg": 1.0}]
    cards = visible_task_cards(live)
    assert [task["t"] for task in cards] == ["Research", "Done"]
