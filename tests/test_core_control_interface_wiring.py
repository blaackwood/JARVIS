from __future__ import annotations

from core.intelligence import desktop as intelligence_desktop
from core.intelligence import perception
from core.intelligence import watch_engine
from core.tasks import desktop as tasks_desktop


def test_core_composition_root_preserves_live_registry_and_routes_observation(
    tmp_path, monkeypatch
):
    class FakeTasks:
        pass

    class FakeWatchEngine:
        def __init__(self, path, *, notify, mission_start):
            self.path = path
            self.notify = notify
            self.mission_start = mission_start
            self.shutdown_called = False

        def list_watches(self):
            return [{"name": "test-watch"}]

        def recent_events(self, count):
            return [{"message": "test-event"}][:count]

        def shutdown(self):
            self.shutdown_called = True

    task_engine = FakeTasks()
    watch_instances = []
    attach_calls = []
    observe_calls = []
    notify = lambda message: None
    player = object()
    registry = object()

    monkeypatch.setattr(intelligence_desktop, "_runtime", None)
    monkeypatch.setattr(intelligence_desktop, "_player", None)
    monkeypatch.setattr(intelligence_desktop, "_notify", None)
    monkeypatch.setattr(intelligence_desktop, "app_data_dir", lambda: tmp_path)
    monkeypatch.setattr(
        tasks_desktop, "attach",
        lambda *args, **kwargs: attach_calls.append((args, kwargs)),
    )
    monkeypatch.setattr(tasks_desktop, "ensure", lambda _player=None: task_engine)

    def make_watch(*args, **kwargs):
        instance = FakeWatchEngine(*args, **kwargs)
        watch_instances.append(instance)
        return instance

    monkeypatch.setattr(watch_engine, "WatchEngine", make_watch)
    monkeypatch.setattr(
        perception, "collect_snapshot",
        lambda **kwargs: observe_calls.append(kwargs) or {"system": {"ok": True}},
    )

    runtime = intelligence_desktop.attach(
        player, action_registry=registry, notify=notify
    )
    assert attach_calls == [((player,), {"action_registry": registry})]
    assert runtime.tasks is task_engine
    assert runtime.watches is watch_instances[0]
    assert runtime.watches.mission_start is not None

    snapshot = runtime.observe(
        include_screen=True,
        include_processes=True,
        include_startup=True,
        include_devices=False,
    )
    assert snapshot["system"] == {"ok": True}
    assert snapshot["watches"] == [{"name": "test-watch"}]
    assert snapshot["recent_events"] == [{"message": "test-event"}]
    assert observe_calls == [{
        "include_screen": True,
        "include_tasks": True,
        "include_devices": False,
        "entity_id": "",
        "include_processes": True,
        "include_network": False,
        "include_screen_text": False,
        "include_visual": False,
        "entity_domain": "",
        "include_startup": True,
    }]

    intelligence_desktop.shutdown()
    assert watch_instances[0].shutdown_called
