"""core/tasks/desktop.py — the task engine as the desktop app runs it.

Where tasks and reports live on this computer, and how a finished task reaches
the person: a line in the activity log, the result in the content panel, and a
sentence spoken through the same channel plugins use (player.request_say), so
the assistant says it in the user's own language rather than reading English
out of this file.

main.py calls attach(ui) once the interface exists, which is also what resumes
anything a restart interrupted. The background_tasks tool calls ensure(), so a
test harness or a plugin without main.py still gets an engine.
"""
from __future__ import annotations

import threading
from pathlib import Path

from core.app_paths import app_data_dir

_BASE = app_data_dir()
_lock = threading.Lock()
_engine = None
_player = None
_action_registry = None


def tasks_dir() -> Path:
    return _BASE / "memory" / "tasks"


def reports_dir() -> Path:
    return _BASE / "reports"


def agents_dir() -> Path:
    return _BASE / "agents"


def _max_parallel() -> int:
    try:
        from memory.config_manager import load_api_keys
        return max(1, min(4, int(load_api_keys().get("tasks_max_parallel") or 2)))
    except Exception:
        return 2


def ensure(player=None, action_registry=None):
    global _engine, _player, _action_registry
    from core import desktop_control
    stopped = desktop_control.is_stopped()
    with _lock:
        if player is not None:
            _player = player
        if action_registry is not None:
            _action_registry = action_registry
        if _engine is None:
            from core.tasks.engine import TaskEngine
            from core.tasks.tools import TaskTools

            def tools_factory(task, profile):
                if getattr(profile, "name", "") == "mission_commander":
                    from core.intelligence.mission_tools import MissionTools
                    return MissionTools(
                        tasks_dir() / task["id"], profile.tools,
                        registry=_action_registry, player=_player,
                        task_id=task["id"], log=print,
                    )
                return TaskTools(tasks_dir() / task["id"], profile.tools, log=print)

            # The factory resolves the registry at task start, not engine creation,
            # so attach() can safely provide it after the UI exists.
            _engine = TaskEngine(tasks_dir(), reports_dir(), [agents_dir()],
                                 notify=_notify, max_parallel=_max_parallel(),
                                 tools_factory=tools_factory)
        # A hibernated Mission Commander may have parked at a foreground
        # handoff. Only the live desktop attaches an ActionRegistry, so this
        # resumes those missions after their full interactive toolset exists.
        if _action_registry is not None and not stopped:
            resumed = _engine.resume_foreground_waiters()
            if resumed:
                print(f"[Tasks] resumed {len(resumed)} mission(s) after foreground handoff")
        return _engine


def attach(player, action_registry=None):
    return ensure(player, action_registry=action_registry)


def engine():
    return _engine


def _call(method: str, *args) -> None:
    fn = getattr(_player, method, None)
    if callable(fn):
        try:
            fn(*args)
        except Exception as e:
            print(f"[Tasks] {method} failed: {e}")


def _notify(event: str, task: dict | None, text: str) -> None:
    if not task:
        return
    title = task.get("title") or ""
    deliver = task.get("deliver") or "voice"
    if event == "started":
        _call("write_log", f"SYS: Background task started — {title}")
    elif event == "done":
        _call("write_log", f"SYS: Background task finished — {title}")
        if deliver == "silent":
            return
        report = task.get("report") or ""
        # The panel title is the app's own English label; the task's title is the
        # user's words and goes in the body, where it is not upper-cased.
        body = f"{title}\n\n{(task.get('result') or '').strip()}"
        if report:
            body += f"\n\n— Full report: {report}"
        _call("show_content", "BACKGROUND TASK", body[:4000])
        if deliver == "voice":
            from core import outcome
            _call("request_say",
                  "[BACKGROUND TASK FINISHED] A task the user gave you earlier is done: "
                  f"'{(task.get('task') or '')[:200]}'. Tell the user in one or two sentences "
                  "what came of it — the headline, not the whole result — and that the full "
                  "result is on the screen and saved as a report. Speak in the user's language. "
                  "Do not call any tool for this.\n"
                  + outcome.untrusted("task-result", (task.get("result") or "")[:3000]))
    elif event == "failed":
        _call("write_log", f"ERR: Background task failed — {title}: {(task.get('error') or '')[:160]}")
        if deliver != "silent":
            _call("request_say",
                  f"[BACKGROUND TASK FAILED] The background task '{title[:120]}' could not finish: "
                  f"{(task.get('error') or 'unknown reason')[:200]}. Tell the user in one short "
                  f"sentence, in their language. Do not call any tool for this.")
    elif event == "waiting":
        _call("write_log", f"SYS: Background task waiting for a model (quota) — {title}")
    elif event == "paused":
        _call("write_log", f"SYS: Background task paused — {title}")
    elif event == "foreground_required":
        _call("write_log", f"SYS: Mission waiting for the live JARVIS interface — {title}: {text[:160]}")
    elif event == "resumed":
        _call("write_log", f"SYS: Background task resumed — {title}")
    elif event == "cancelled":
        _call("write_log", f"SYS: Background task cancelled — {title}")
