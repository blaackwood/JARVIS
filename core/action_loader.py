"""
Action discovery, validation, and dispatch — the built-in twin of plugin_loader.

Every actions/*.py that exposes a module-level ``TOOL`` dict is auto-discovered
here, exactly like a drop-in plugin, so main.py never has to hardcode a tool
declaration or a dispatch branch for it. Adding a new bundled action is then the
same one-file operation as writing a plugin: define ``TOOL`` and a handler.

``TOOL`` shape (see actions/open_app.py for a live example):

    TOOL = {
        "name":        "open_app",              # unique, ^[a-zA-Z_][a-zA-Z0-9_]{0,63}$
        "description":  "...",                   # what Gemini reads to route the call
        "parameters":  {"type": "OBJECT", ...}, # Gemini function-declaration schema
        "handler":      open_app,                # the callable to run
    }

The handler is invoked through signature introspection: it receives ``parameters``
plus whichever of ``player`` / ``speak`` / ``response`` / ``session_memory`` it
actually declares — so existing action signatures work unchanged.

Discovery runs once at startup; import errors, validation errors, and name
collisions are logged and the offending file is skipped — they NEVER raise out
of discover_actions() and never abort the scan of the remaining files.
"""
from __future__ import annotations

import importlib.util
import inspect
import re
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
_DEFAULT_PARAMS = {"type": "OBJECT", "properties": {}}
_CTX_KEYS = ("player", "speak", "speak_beat", "notify", "response", "session_memory")


# A tool may declare that the model should NOT be held up waiting for it.
# `behavior` goes to the API with the declaration; `scheduling` decides when the
# eventual result is allowed back into the conversation:
#   WHEN_IDLE  — wait for a gap in the speech (the sane default)
#   SILENT     — record it, do not prompt a reply (the tool already announced)
#   INTERRUPT  — cut in immediately (only when the answer cannot wait)
_BEHAVIORS = ("BLOCKING", "NON_BLOCKING")
_SCHEDULING = ("WHEN_IDLE", "SILENT", "INTERRUPT")


# Keys this project puts on a declaration for its own bookkeeping. They live
# here because this file documents what a TOOL dict may contain, and both
# loaders produce them.
#
# THEY MUST NEVER REACH A VENDOR. Gemini validates function declarations
# against a fixed schema and an unknown field is an error, not something it
# ignores — so main.py calls strip_meta() before building the Live config.
#
# The definition is here rather than in providers/schema.py, which is the only
# other place that cares, because main.py must be able to strip them WITHOUT
# importing providers: a default install never loads that package, and the
# measured cost of deciding not to is the release's headline number.
META_KEYS = ("tier", "brief")


def strip_meta(decls):
    """Declarations without META_KEYS. Non-dict entries pass through untouched;
    a declaration carrying none is returned as the same object, so what an API
    receives is byte-for-byte what it received before these keys existed."""
    out = []
    for decl in decls:
        if isinstance(decl, dict) and any(k in decl for k in META_KEYS):
            out.append({k: v for k, v in decl.items() if k not in META_KEYS})
        else:
            out.append(decl)
    return out


def _opt_upper(value, allowed: tuple[str, ...]) -> Optional[str]:
    v = str(value or "").strip().upper()
    return v if v in allowed else None

def _opt_tier(value) -> Optional[str]:
    """"core" or "extra" from a declaration, or None when it did not say.

    Anything else is treated as "did not say" rather than as an error: a typo
    should fall back to the default ranking, not stop a working tool loading.
    """
    text = str(value or "").strip().lower()
    return text if text in ("core", "extra") else None


def _opt_text(value) -> Optional[str]:
    text = str(value or "").strip()
    return text or None


@dataclass
class ActionRecord:
    name: str
    description: str = ""
    parameters: dict = field(default_factory=lambda: dict(_DEFAULT_PARAMS))
    handler: Optional[Callable] = None
    file: str = ""
    valid: bool = False
    error: str = ""
    behavior: Optional[str] = None     # None = the API's default (blocking)
    scheduling: Optional[str] = None   # None = the API's default (WHEN_IDLE)
    # Read by providers/schema.py when a small model gets a tool budget; never
    # sent to any API — main.py strips both before the Gemini config is built.
    #   tier   "core" | "extra" — this file's own opinion of whether it should
    #          survive a tight budget, instead of that being decided by the
    #          order files happen to be discovered in.
    #   brief  a short description used in place of the long one when a budget
    #          is in force. Nothing is deleted: Gemini still gets the full text.
    tier: Optional[str] = None
    brief: Optional[str] = None


class ActionRegistry:
    def __init__(self, actions: dict[str, ActionRecord], logger: Callable[[str], None]):
        self._actions = actions          # name -> ActionRecord, VALID entries only
        self._all_records: list[ActionRecord] = []
        self._logger = logger

    # -- called by main.py at LiveConnectConfig build time --
    def get_tool_declarations(self) -> list[dict]:
        out = []
        for rec in self._actions.values():
            description = rec.description
            if rec.name in {"show_visual", "present_visual_lesson"}:
                try:
                    from core.i18n import visual_content_instruction
                    description = (description + "\n\n" + visual_content_instruction()).strip()
                except Exception:
                    pass
            decl = {"name": rec.name, "description": description,
                    "parameters": rec.parameters}
            if rec.behavior:
                decl["behavior"] = rec.behavior
            # Budget metadata. NOT part of any API's schema — main.py calls
            # providers.schema.strip_meta() before the Gemini config is built,
            # and budget() consumes them on the local-engine path.
            if rec.tier:
                decl["tier"] = rec.tier
            if rec.brief:
                decl["brief"] = rec.brief
            out.append(decl)
        return out

    def has(self, name: str) -> bool:
        return name in self._actions

    def scheduling(self, name: str) -> Optional[str]:
        """How this action's result should re-enter the conversation, if it said."""
        rec = self._actions.get(name)
        return rec.scheduling if rec else None

    def names(self) -> set[str]:
        return set(self._actions.keys())

    # -- called by main.py from _execute_tool --
    def run(self, name: str, parameters: dict, ctx: dict | None = None) -> str:
        started = time.perf_counter()
        action_id = ""
        try:
            from core.action_journal import start_action, finish_action, classify_result
            action_id = start_action(name, parameters)
        except Exception:
            pass
        try:
            result = self._run_impl(name, parameters, ctx)
            if action_id:
                try:
                    from core.action_journal import finish_action
                    status = classify_result(result)
                    finish_action(action_id, status, (time.perf_counter() - started) * 1000)
                except Exception:
                    pass
            return result
        except Exception:
            if action_id:
                try:
                    from core.action_journal import finish_action
                    finish_action(action_id, "exception", (time.perf_counter() - started) * 1000)
                except Exception:
                    pass
            raise

    def _run_impl(self, name: str, parameters: dict, ctx: dict | None = None) -> str:
        rec = self._actions.get(name)
        if rec is None or not rec.valid:
            return f"Action '{name}' is not available."
        try:
            from core import desktop_access, desktop_control
            from core.authorization import authorize, record, CLASS_LABELS
            action_class, decision = authorize(name, parameters)

            mode_controlled = (
                desktop_access.requires_access(name)
                or (name == "jarvis_intelligence"
                    and str(parameters.get("action") or "").lower()
                    in {"mission_start", "mission_resume", "watch_add"})
            )
            if mode_controlled:
                allowed, mode_reason = desktop_control.mode_allows_action(
                    name, parameters, action_class
                )
                if not allowed:
                    record("action_blocked", action_class, "deny", "autonomy_mode", name)
                    return mode_reason

            if desktop_access.requires_access(name):
                required = desktop_access.required_scopes(name, parameters)
                missing = desktop_access.missing_scopes(required)
                if missing:
                    record("desktop_scopes_required", "desktop_access", "deny",
                           "permission_gate", name)
                    return (
                        "DESKTOP_SCOPE_REQUIRED: this action needs the following "
                        "permission scopes: " + ", ".join(missing) +
                        ". Ask the user to select the appropriate autonomy mode "
                        "through desktop_access action=set_mode. Nothing was executed."
                    )

            def _invoke_handler():
                if not desktop_access.requires_access(name):
                    return _call_handler(rec.handler, parameters, ctx or {}) or "Done."
                # Permissions may expire or the user may change modes while a
                # confirmation banner is visible; validate again at commit time.
                allowed_now, reason_now = desktop_control.mode_allows_action(
                    name, parameters, action_class
                )
                if not allowed_now:
                    record("action_blocked_before_execution", action_class, "deny",
                           "execution_recheck", name)
                    return reason_now
                missing_now = desktop_access.missing_scopes(
                    desktop_access.required_scopes(name, parameters)
                )
                if missing_now:
                    record("desktop_scopes_expired_before_execution", "desktop_access",
                           "deny", "execution_recheck", name)
                    return (
                        "DESKTOP_SCOPE_REQUIRED: permission changed or expired before "
                        "execution: " + ", ".join(missing_now) + ". Nothing was executed."
                    )
                # Read-only observations and safety-management controls remain
                # available during a latched stop; neither starts desktop input.
                if action_class == "read_only":
                    return _call_handler(rec.handler, parameters, ctx or {}) or "Done."
                if (name == "jarvis_intelligence"
                        and str(parameters.get("action") or "").lower()
                        in {"mission_pause", "mission_finish", "mission_cancel", "watch_remove"}):
                    return _call_handler(rec.handler, parameters, ctx or {}) or "Done."
                if not desktop_control.begin_operation(name):
                    return "DESKTOP_EMERGENCY_STOP: no computer action was executed."
                operation = str(parameters.get("action") or "execute").strip()[:40]
                operation_ref = f"{name}:{operation}"
                record("desktop_action_started", action_class, "active",
                       "desktop_control", operation_ref)
                try:
                    try:
                        safe_target = (
                            parameters.get("description")
                            or parameters.get("target")
                            or parameters.get("app_name")
                            or parameters.get("title")
                            or parameters.get("selector")
                            or ""
                        )
                        if name == "browser_control" and parameters.get("url"):
                            from urllib.parse import urlsplit
                            safe_target = urlsplit(str(parameters.get("url"))).hostname or "página"
                        if operation in {"type", "smart_type", "paste", "fill_form"}:
                            raw_text = parameters.get("text")
                            char_count = len(str(raw_text or "")) if raw_text is not None else 0
                            safe_target = (
                                f"texto ({char_count} caracteres)"
                                if operation != "fill_form" else "campos do formulário"
                            )
                        safe_target = str(safe_target or "").replace("\n", " ")[:72]
                        target_note = f" — {safe_target}" if safe_target else ""
                        self._logger(
                            f"SYS: JARVIS computer control active — "
                            f"{desktop_control.MODE_LABELS.get(desktop_control.current_mode(), desktop_control.current_mode())}: "
                            f"{name}/{operation}{target_note}. Acompanhando a ação na tela."
                        )
                    except Exception:
                        pass
                    if desktop_control.is_stopped():
                        return "DESKTOP_EMERGENCY_STOP: no computer action was executed."
                    return _call_handler(rec.handler, parameters, ctx or {}) or "Done."
                finally:
                    desktop_control.end_operation(name)
                    record("desktop_action_finished", action_class, "idle",
                           "desktop_control", operation_ref)
                    try:
                        self._logger("SYS: JARVIS computer control action finished.")
                    except Exception:
                        pass
            if (decision == "confirm"
                    and desktop_access.may_run_code_without_repeat_confirmation(name, action_class)):
                decision = "allow"
                record("desktop_access_auto_allowed", action_class, "allow",
                       "persistent_user_grant", name)
            if (name == "send_message"
                    and parameters.get("_jarvis_mission_force_confirmation") is True
                    and decision != "deny"):
                action_class = "external_commitment"
                decision = "confirm"
                record("mission_confirmation_required", action_class, decision, "mission", name)
            if decision == "deny":
                record("action_blocked", action_class, decision, "policy", name)
                return (f"Action blocked by Jarvis authorization policy: "
                        f"{CLASS_LABELS.get(action_class, action_class)}. "
                        "Nothing was executed.")
            if decision == "confirm" and name not in {"computer_settings", "background_tasks"}:
                from core import confirm
                if confirm.pending_title():
                    return "A confirmation is already pending on the screen; answer it first. Nothing else was executed."

                screen_target = None
                detail_extra = ""
                if name == "file_processor":
                    file_name = str(parameters.get("file_path") or "selected file").replace("\\", "/").rsplit("/", 1)[-1]
                    operation = str(parameters.get("action") or "analyze")[:80]
                    target_format = str(parameters.get("format") or "")
                    detail_extra = (
                        f"Selected file: {file_name[:120]}. Operation: {operation}. "
                        + (f"Output format: {target_format[:40]}. " if target_format else "")
                        + "This operation may create or replace an output file."
                    )
                if name == "send_message":
                    from html import escape as html_escape
                    receiver = " ".join(str(parameters.get("receiver") or "Unknown recipient").split())[:120]
                    platform = " ".join(str(parameters.get("platform") or "WhatsApp").split())[:50]
                    raw_message = " ".join(str(parameters.get("message_text") or "").split())
                    was_truncated = len(raw_message) > 600
                    message = html_escape(raw_message[:600])
                    detail_extra = (
                        f"Recipient: {html_escape(receiver)}. Platform: {html_escape(platform)}. "
                        f"Exact message: {message}"
                        + (" [message preview truncated]" if was_truncated else "")
                    )
                if name == "home_assistant" and str(parameters.get("action") or "").lower() in {"area_control", "floor_control"}:
                    from html import escape as html_escape
                    from core.intelligence.home_assistant import HomeAssistantClient, _validate_service
                    try:
                        client = HomeAssistantClient()
                        is_floor = str(parameters.get("action") or "").lower() == "floor_control"
                        scope_type = "floor" if is_floor else "area"
                        scope_label = "Floor" if is_floor else "Room"
                        id_key = "floor_id" if is_floor else "area_id"
                        name_key = "floor_name" if is_floor else "area_name"
                        expected_key = "_jarvis_floor_expected_entities" if is_floor else "_jarvis_area_expected_entities"
                        scope_id = str(parameters.get(id_key) or "").strip()
                        domain = str(parameters.get("domain") or "").strip().lower()
                        service = str(parameters.get("service") or "").strip().lower()
                        data = parameters.get("data") if isinstance(parameters.get("data"), dict) else {}
                        _validate_service(domain, service, f"{domain}.jarvis_preflight", data)
                        list_scopes = client.list_floors if is_floor else client.list_areas
                        list_entities = client.list_floor_entities if is_floor else client.list_area_entities
                        scopes = list_scopes(limit=100 if is_floor else 200)
                        scope = next((row for row in scopes if row.get(id_key) == scope_id), None)
                        if scope is None:
                            return f"GROUP_CONTROL_BLOCKED: the selected {scope_label.lower()} could not be verified in Home Assistant. Nothing was executed."
                        scope_entities = list_entities(scope_id, limit=200)
                        targets = [
                            row for row in scope_entities
                            if row.get("controllable") and row.get("domain") == domain
                        ]
                        if not targets:
                            return f"GROUP_CONTROL_BLOCKED: no controllable {domain} devices were found on {scope_label.lower()} {scope.get('name')}. Nothing was executed."
                        if len(targets) > 30:
                            return f"GROUP_CONTROL_BLOCKED: this {scope_label.lower()} exceeds the 30-device safety limit. Nothing was executed."
                        if domain == "climate":
                            option_fields = {
                                "hvac_mode": "hvac_modes",
                                "fan_mode": "fan_modes",
                                "swing_mode": "swing_modes",
                                "preset_mode": "preset_modes",
                            }
                            for target in targets:
                                state = client.get_state(str(target["entity_id"]))
                                attrs = state.get("attributes") or {}
                                for requested_field, supported_field in option_fields.items():
                                    requested = data.get(requested_field)
                                    if requested is None:
                                        continue
                                    supported = attrs.get(supported_field)
                                    if not isinstance(supported, (list, tuple)) or not any(
                                        str(value).casefold() == str(requested).casefold()
                                        for value in supported
                                    ):
                                        return (
                                            f"GROUP_CONTROL_BLOCKED: {target.get('name') or target['entity_id']} "
                                            f"does not report the requested {requested_field}. Nothing was executed."
                                        )
                                for key in ("temperature", "target_temp_high", "target_temp_low"):
                                    if key in data:
                                        value = float(data[key])
                                        minimum = attrs.get("min_temp")
                                        maximum = attrs.get("max_temp")
                                        if minimum is not None and value < float(minimum):
                                            return f"GROUP_CONTROL_BLOCKED: {target.get('name') or target['entity_id']} has a minimum of {minimum} degrees. Nothing was executed."
                                        if maximum is not None and value > float(maximum):
                                            return f"GROUP_CONTROL_BLOCKED: {target.get('name') or target['entity_id']} has a maximum of {maximum} degrees. Nothing was executed."
                        parameters[expected_key] = [
                            str(row["entity_id"]) for row in targets
                        ]
                        target_preview = "; ".join(
                            f"{html_escape(str(row.get('name') or row['entity_id'])[:60])} "
                            f"({html_escape(str(row['entity_id'])[:80])})"
                            for row in targets
                        )
                        data_preview = ", ".join(
                            f"{html_escape(str(key)[:40])}={html_escape(str(value)[:60])}"
                            for key, value in sorted(data.items())
                        )
                        detail_extra = (
                            f"{scope_label}: {html_escape(str(scope.get('name') or scope_id)[:100])} ({html_escape(scope_id)}). "
                            f"Operation: {html_escape(domain)}.{html_escape(service)}. "
                            f"Devices ({len(targets)}): {target_preview}. "
                            + (f"Settings: {data_preview}. " if data_preview else "")
                            + "The device list will be checked again after approval; if it changes, nothing will be executed."
                        )
                    except Exception as exc:
                        return f"GROUP_CONTROL_BLOCKED: could not verify the selected location and its devices ({str(exc)[:160]}). Nothing was executed."
                if name == "screen_perception":
                    # The HUD itself takes foreground focus when the human
                    # approves. Capture the exact target window identity before
                    # showing it, then restore that same PID/HWND and take a
                    # fresh UIA snapshot before executing the approved action.
                    from core import screenview
                    view = screenview.look()
                    if (view.degraded or view.source not in {"uia", "ax", "atspi"}
                            or not view.pid or not view.window_handle):
                        record("action_blocked", action_class, "target_unavailable",
                               "preflight", name)
                        return ("SCREEN_UNAVAILABLE: the target window could not be "
                                "safely identified before confirmation. Nothing was executed.")
                    screen_target = (view.pid, view.window_handle, view.title)
                    label = (parameters.get("target") or parameters.get("key")
                             or parameters.get("action") or "screen action")
                    detail_extra = (
                        f"Target window: {view.title[:120]} ({view.app}). "
                        f"Control/action: {str(label)[:100]}. "
                        "After approval, Jarvis will restore this exact window "
                        "and re-check the control before acting."
                    )

                title = f"Authorize action: {name}"
                detail = (f"Class: {CLASS_LABELS.get(action_class, action_class)}. "
                          "Review the requested operation and confirm on the Jarvis interface. "
                          + detail_extra)

                def _run_after_human():
                    if screen_target is not None:
                        from core import screenview
                        target_pid, target_handle, target_title = screen_target
                        if not screenview.activate_window(
                                target_pid, target_handle, target_title):
                            record("action_blocked", action_class,
                                   "target_restore_failed", "human_confirmed", name)
                            return ("ACTION_NOT_EXECUTED: the original target window "
                                    "could not be restored after approval.")
                        fresh = screenview.look()
                        if (fresh.degraded or fresh.pid != target_pid
                                or fresh.title != target_title):
                            record("action_blocked", action_class,
                                   "target_changed_after_approval", "human_confirmed", name)
                            return ("ACTION_NOT_EXECUTED: the target window changed "
                                    "after approval; inspect it and request confirmation again.")
                    record("action_confirmed", action_class, "allow_once",
                           "human_confirmed", name)
                    return _invoke_handler()

                # This registry runs in an executor thread. Keep the
                # original Live function call open until the human decides and
                # the action has finished, so Gemini receives one final result.
                return confirm.request(key=name, title=title, detail=detail,
                                       run=_run_after_human, wait_for_result=True)
            if decision == "allow":
                record("action_allowed", action_class, decision, "policy", name)
            return _invoke_handler()
        except Exception as e:
            self._logger(f"Action '{name}' crashed during run(): {e}")
            traceback.print_exc()
            return f"Tool '{name}' failed: {e}"


def _call_handler(fn: Callable, parameters: dict, ctx: dict) -> str:
    """Invoke the handler passing only the context kwargs it actually declares
    (or all of them if it has **kwargs), so each action's existing signature
    works unchanged."""
    sig = inspect.signature(fn)
    has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
    kwargs = {}
    for key in _CTX_KEYS:
        if has_var_kw or key in sig.parameters:
            kwargs[key] = ctx.get(key)
    return fn(parameters=parameters, **kwargs)


def _validate(module, filename: str) -> ActionRecord:
    """Returns an ActionRecord; .valid=False + .error set on any problem. Never raises."""
    tool = getattr(module, "TOOL", None)
    if not isinstance(tool, dict):
        return ActionRecord(name=Path(filename).stem, file=filename,
                            error="No module-level TOOL dict (not a discoverable action).")

    name = tool.get("name")
    if not isinstance(name, str) or not _NAME_RE.match(name):
        return ActionRecord(name=str(name or Path(filename).stem), file=filename,
                            error="TOOL['name'] missing or not a valid identifier.")

    description = tool.get("description")
    if not isinstance(description, str) or not description.strip():
        return ActionRecord(name=name, file=filename,
                            error="TOOL['description'] missing or empty.")

    parameters = tool.get("parameters", _DEFAULT_PARAMS)
    if not isinstance(parameters, dict) or parameters.get("type") != "OBJECT":
        return ActionRecord(name=name, file=filename,
                            error="TOOL['parameters'] must be a dict with \"type\": \"OBJECT\".")

    handler = tool.get("handler")
    if not callable(handler):
        return ActionRecord(name=name, file=filename,
                            error="TOOL['handler'] missing or not callable.")

    return ActionRecord(name=name, description=description.strip(), parameters=parameters,
                        handler=handler, file=filename, valid=True, error="",
                        behavior=_opt_upper(tool.get("behavior"), _BEHAVIORS),
                        scheduling=_opt_upper(tool.get("scheduling"), _SCHEDULING),
                        tier=_opt_tier(tool.get("tier")),
                        brief=_opt_text(tool.get("brief")))


def discover_actions(actions_dir: Path, reserved_names: set[str] | None = None,
                     logger: Callable[[str], None] = print) -> ActionRegistry:
    """
    Scans actions_dir for *.py files (skips files starting with '_'). A file is
    only treated as an action if it exposes a module-level TOOL dict; files
    without one (shared helpers, capture-only modules) are silently ignored.
    Import/validation errors and name collisions are logged and the file is
    skipped — they NEVER raise out of this function.
    """
    reserved = reserved_names or set()
    actions_dir.mkdir(parents=True, exist_ok=True)
    valid: dict[str, ActionRecord] = {}
    all_records: list[ActionRecord] = []

    files = sorted(actions_dir.glob("*.py"), key=lambda p: p.name)  # deterministic order
    for path in files:
        if path.name.startswith("_"):
            continue
        try:
            module_name = f"actions.{path.stem}"
            # Reuse the already-imported module when present so handlers are the
            # same objects the rest of the app holds.
            module = sys.modules.get(module_name)
            if module is None:
                spec = importlib.util.spec_from_file_location(module_name, path)
                if spec is None or spec.loader is None:
                    raise ImportError("could not build import spec")
                module = importlib.util.module_from_spec(spec)
                sys.modules[module_name] = module
                try:
                    spec.loader.exec_module(module)
                except Exception:
                    sys.modules.pop(module_name, None)
                    raise

            if getattr(module, "TOOL", None) is None:
                continue   # not an action file — a helper/capture-only module

            rec = _validate(module, path.name)

            if rec.valid and rec.name in reserved:
                rec = ActionRecord(name=rec.name, file=path.name,
                                   error=f"Name '{rec.name}' collides with a reserved core tool — rejected.")
            elif rec.valid and rec.name in valid:
                other = valid[rec.name].file
                rec = ActionRecord(name=rec.name, file=path.name,
                                   error=f"Name '{rec.name}' already used by action '{other}' — rejected.")

        except Exception as e:
            rec = ActionRecord(name=path.stem, file=path.name,
                               error=f"Failed to load: {e}")
            traceback.print_exc()

        all_records.append(rec)
        if rec.valid:
            valid[rec.name] = rec
            logger(f"Action loaded: {rec.name} ({path.name})")
        else:
            # Only log a rejection if the file actually tried to be an action.
            logger(f"Action rejected: {path.name} — {rec.error}")

    registry = ActionRegistry(valid, logger)
    registry._all_records = all_records
    logger(f"Action discovery complete: {len(valid)} active.")
    return registry
