from visual_novo.starter_tasks import default_starter_tasks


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
