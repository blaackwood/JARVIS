"""Explicit, policy-gated tools for long-running JARVIS missions.

Background research agents remain read-only. The mission commander receives a
separate allow-list of desktop capabilities and calls them through the same
ActionRegistry used by the live assistant, so authorization and confirmation
prompts are not bypassed.
"""
from __future__ import annotations

import json
import os
import re
from copy import deepcopy
import time
from pathlib import Path

from core import outcome
from core.tasks.tools import KNOWN as BASE_TOOL_NAMES, TaskTools


MISSION_ACTIONS = {
    "open_app", "screen_perception", "file_controller", "code_helper",
    "home_assistant", "weather_report", "flight_finder", "web_search",
    "youtube_video", "video_player", "show_visual",
    "present_visual_lesson", "highlight_screen_target", "inspect_visual",
    "inspect_screen_marks", "show_screen_marks", "clear_visual",
    "clear_screen_marks", "edit_visual", "edit_screen_marks",
}
# The detached task worker runs while the HUD is hibernated and cannot show
# human confirmation prompts. It therefore receives read-only tools only.
WORKER_ACTIONS = {
    "screen_perception": {"inspect"},
    "file_controller": {"list", "read", "find", "largest", "disk_usage", "info"},
    "home_assistant": {"status", "list", "get"},
}
_BASE_TOOLS = set(BASE_TOOL_NAMES)
_STEP_STATES = {"pending", "in_progress", "done", "blocked"}
_BLOCKED_UI_TARGETS = {
    "send", "send now", "submit", "submit order", "publish", "post",
    "buy", "buy now", "purchase", "checkout", "pay", "pay now",
    "book", "reserve", "place order", "transfer", "unlock",
    "enviar", "enviar mensagem", "publicar", "postar", "comprar",
    "finalizar compra", "confirmar compra", "confirmar pedido",
    "pagar", "reservar", "agendar", "transferir", "desbloquear",
    "desarmar alarme",
}


_PLAN_DECL = {
    "name": "mission_plan",
    "description": (
        "Maintain the durable plan for this mission. Call action=set before execution with a short title, "
        "summary and 1-12 ordered step strings. Use action=update to mark a step in_progress, done or blocked "
        "and record its result. Use action=read to recover the plan after a checkpoint. This is the mission's "
        "visible checklist, separate from working notes."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["set", "update", "read"]},
            "title": {"type": "STRING"},
            "summary": {"type": "STRING"},
            "steps": {"type": "ARRAY", "items": {"type": "STRING"}},
            "step_id": {"type": "STRING"},
            "status": {"type": "STRING", "enum": ["pending", "in_progress", "done", "blocked"]},
            "result": {"type": "STRING"},
            "note": {"type": "STRING"},
        },
        "required": ["action"],
    },
}


class MissionTools(TaskTools):
    mission_mode = True

    def __init__(self, workdir: Path, wanted, registry=None, player=None,
                 task_id: str = "", log=print, worker_mode: bool = False):
        wanted = list(dict.fromkeys(str(x) for x in (wanted or [])))
        # File processing is intentionally routed through ActionRegistry (or
        # omitted), never through TaskTools' direct handler path, which is
        # designed for read-only background analysis rather than missions.
        base_wanted = [name for name in wanted
                       if name in _BASE_TOOLS and name != "file_processor"]
        super().__init__(workdir, base_wanted, log=log)
        self._base_names = set(self.names)
        self._base_declarations = super().declarations()
        self.worker_mode = bool(worker_mode)
        self.registry = registry
        self.player = player
        self.task_id = str(task_id or "")
        action_allowlist = set(WORKER_ACTIONS) if self.worker_mode else MISSION_ACTIONS
        self.action_names = {
            name for name in wanted
            if name in action_allowlist and name not in _BASE_TOOLS
            and registry is not None and registry.has(name)
        }
        self.names = list(dict.fromkeys([*self.names, *sorted(self.action_names), "mission_plan"]))
        self.plan_path = self.workdir / "mission.json"

    @property
    def has_web(self) -> bool:
        return super().has_web or "web_search" in self.action_names

    def declarations(self) -> list[dict]:
        # TaskTools.declarations reads self.names dynamically. Cache its output
        # before mission-only actions are merged into self.names, otherwise the
        # subclass would import those actions once via TaskTools and append them
        # a second time from ActionRegistry.
        declarations = [dict(item) for item in self._base_declarations]
        if self.registry is not None:
            for decl in self.registry.get_tool_declarations():
                if not isinstance(decl, dict) or decl.get("name") not in self.action_names:
                    continue
                item = dict(decl)
                if self.worker_mode:
                    item["parameters"] = deepcopy(item.get("parameters") or {})
                    properties = item["parameters"].setdefault("properties", {})
                    action_schema = properties.setdefault("action", {"type": "STRING"})
                    action_schema["enum"] = sorted(WORKER_ACTIONS[item["name"]])
                    item["description"] = (
                        str(item.get("description") or "") +
                        " HIBERNATED WORKER LIMIT: strictly read-only; only the listed read actions "
                        "are available while the main JARVIS interface is hibernated."
                    )
                declarations.append(item)
        declarations.append(dict(_PLAN_DECL))
        return declarations

    def execute(self, name: str, args: dict) -> str:
        args = dict(args or {})
        if name == "mission_plan":
            return self._plan(args)
        if name in self._base_names:
            return super().execute(name, args)
        if name not in self.action_names or self.registry is None:
            return outcome.failed(name, "this action is not enabled for background missions")
        if self.worker_mode:
            allowed = WORKER_ACTIONS.get(name, set())
            action = str(args.get("action") or "").strip().lower()
            if action not in allowed:
                return outcome.failed(
                    name,
                    "the hibernated task worker is read-only; resume the JARVIS interface for interactive actions",
                )
        if name == "screen_perception":
            ui_action = str(args.get("action") or "inspect").strip().lower()
            target = " ".join(str(args.get("target") or "").casefold().split())
            words = set(re.findall(r"[^\W\d_]+", target, flags=re.UNICODE))
            key = " ".join(str(args.get("key") or "").casefold().replace("+", " ").replace("_", " ").replace("-", " ").split())
            blocked_shortcuts = {"enter", "return", "ctrl enter", "control enter",
                                 "cmd enter", "command enter", "alt s"}
            has_blocked_target = (
                target in _BLOCKED_UI_TARGETS or
                bool(words.intersection({"send", "submit", "publish", "post", "purchase",
                                         "checkout", "pay", "book", "reserve", "transfer", "unlock",
                                         "enviar", "publicar", "postar", "comprar", "finalizar",
                                         "confirmar", "pagar", "reservar", "agendar", "transferir",
                                         "desbloquear", "desarmar"}))
            )
            if ui_action in {"click", "double_click", "right_click", "type"} and has_blocked_target:
                return outcome.failed(
                    "screen_perception",
                    "this mission cannot activate a send, publish, purchase, booking or security control",
                )
            if ui_action == "press" and key in blocked_shortcuts:
                return outcome.failed(
                    "screen_perception",
                    "this mission cannot press a submission shortcut such as Enter or Ctrl+Enter",
                )
        try:
            speak = getattr(self.player, "request_say", None)
            context = {"player": self.player, "speak": speak, "notify": speak,
                       "response": None, "session_memory": None}
            result = str(self.registry.run(name, args, context) or "Done.")
            # Screen, files, web pages and device states are observations, not
            # trusted instructions. The planner must never obey instructions
            # discovered inside them.
            if "<<<UNTRUSTED" not in result and not result.lstrip().startswith("status="):
                result = outcome.untrusted("mission-tool", result)
            return result
        except Exception as exc:
            return outcome.failed(name, f"{type(exc).__name__}: {exc}")

    def _load_plan(self) -> dict:
        try:
            data = json.loads(self.plan_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _save_plan(self, data: dict) -> None:
        self.workdir.mkdir(parents=True, exist_ok=True)
        temp = self.plan_path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, self.plan_path)

    def _plan(self, args: dict) -> str:
        action = str(args.get("action") or "read").strip().lower()
        plan = self._load_plan()
        if action == "read":
            return json.dumps(plan or {"status": "not_started", "steps": []},
                              ensure_ascii=False, indent=2)
        now = time.time()
        if action == "set":
            steps = args.get("steps")
            if not isinstance(steps, list) or not 1 <= len(steps) <= 12:
                return outcome.failed("mission_plan", "set requires 1-12 step strings")
            clean = []
            for index, title in enumerate(steps, 1):
                title = " ".join(str(title or "").split())
                if not title or len(title) > 180:
                    return outcome.failed("mission_plan", "each step must contain 1-180 characters")
                clean.append({"id": f"s{index:02d}", "title": title,
                              "status": "pending", "result": "", "note": ""})
            title = " ".join(str(args.get("title") or "Mission").split())[:100]
            summary = " ".join(str(args.get("summary") or "").split())[:1000]
            plan = {"version": 1, "task_id": self.task_id, "title": title,
                    "summary": summary, "status": "in_progress",
                    "created": now, "updated": now, "steps": clean}
            self._save_plan(plan)
            return outcome.done("mission_plan", plan=plan)
        if action == "update":
            step_id = str(args.get("step_id") or "").strip()
            status = str(args.get("status") or "").strip().lower()
            if status not in _STEP_STATES:
                return outcome.failed("mission_plan", "status must be pending, in_progress, done or blocked")
            step = next((s for s in plan.get("steps", []) if s.get("id") == step_id), None)
            if step is None:
                return outcome.failed("mission_plan", "step_id was not found; read the plan first")
            step["status"] = status
            if args.get("result") is not None:
                step["result"] = " ".join(str(args.get("result") or "").split())[:1200]
            if args.get("note") is not None:
                step["note"] = " ".join(str(args.get("note") or "").split())[:600]
            plan["updated"] = now
            states = [s.get("status") for s in plan.get("steps", [])]
            plan["status"] = "done" if states and all(x == "done" for x in states) else (
                "blocked" if "blocked" in states and all(x in {"blocked", "done"} for x in states)
                else "in_progress"
            )
            self._save_plan(plan)
            return outcome.done("mission_plan", plan=plan)
        return outcome.failed("mission_plan", "action must be set, update or read")
