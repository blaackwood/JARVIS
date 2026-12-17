from __future__ import annotations

import json

from core.intelligence.mission_delegation import run_specialist


def _profile(root, name, tools):
    folder = root / "agents"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{name}.md").write_text(
        f"---\nname: {name}\ntitle: Test {name}\ndescription: Test profile\n"
        f"tools: {tools}\nminutes: 2\nrounds: 4\n---\n"
        "Perform the assigned task carefully.\n",
        encoding="utf-8",
    )
    return folder


def test_delegate_uses_restricted_profile_tools_and_isolated_folder(tmp_path):
    profiles = _profile(tmp_path, "quality_reviewer", "notes, write_file, open_app")
    calls = []

    def fake_ask(system, turns, declarations):
        calls.append((system, turns, declarations))
        return {"text": "Review found no blocking defects.", "calls": []}

    result = run_specialist(
        tmp_path / "mission",
        {"agent": "quality_reviewer", "task": "Review the supplied draft."},
        agents_dirs=[profiles], ask_fn=fake_ask, log=lambda *_: None,
    )
    assert "<<<UNTRUSTED" in result
    assert len(calls) == 1
    assert {row["name"] for row in calls[0][2]} == {"notes", "write_file"}
    assert "no desktop" in calls[0][0].lower()
    folders = list((tmp_path / "mission" / "delegates").iterdir())
    assert len(folders) == 1
    assert (folders[0] / "report.md").is_file()
    manifest = json.loads((folders[0] / "delegation.json").read_text(encoding="utf-8"))
    assert manifest["agent"] == "quality_reviewer"


def test_web_specialist_respects_parent_private_memory_lock(tmp_path):
    profiles = _profile(tmp_path, "researcher", "search_web, fetch_page")
    modes, calls = [], []

    result = run_specialist(
        tmp_path / "mission",
        {"agent": "researcher", "task": "Research this topic."},
        agents_dirs=[profiles],
        select_context_mode=lambda mode: modes.append(mode) or False,
        ask_fn=lambda *_: calls.append(True),
        log=lambda *_: None,
    )
    assert result.startswith("status=failed")
    assert modes == ["external_web"]
    assert calls == []


def test_delegate_cannot_call_itself(tmp_path):
    profiles = _profile(tmp_path, "mission_commander", "notes, write_file")
    calls = []
    result = run_specialist(
        tmp_path / "mission",
        {"agent": "mission_commander", "task": "Delegate again."},
        agents_dirs=[profiles], ask_fn=lambda *_: calls.append(True),
        log=lambda *_: None,
    )
    assert result.startswith("status=failed")
    assert calls == []


def test_hibernated_worker_can_delegate_isolated_read_only_analysis(tmp_path):
    profiles = _profile(tmp_path, "quality_reviewer", "notes, write_file, open_app")
    calls = []

    def fake_ask(system, turns, declarations):
        calls.append((system, turns, declarations))
        return {"text": "The draft is coherent; no blocking issue was found.", "calls": []}

    result = run_specialist(
        tmp_path / "mission",
        {"agent": "quality_reviewer", "task": "Review the draft."},
        worker_mode=True, agents_dirs=[profiles], ask_fn=fake_ask,
        log=lambda *_: None,
    )

    assert "<<<UNTRUSTED source=delegated-specialist>>>" in result
    assert len(calls) == 1
    names = {item["name"] for item in calls[0][2]}
    assert names == {"notes", "write_file"}
    assert "no desktop" in calls[0][0].lower()
    folders = list((tmp_path / "mission" / "delegates").iterdir())
    assert len(folders) == 1
    assert (folders[0] / "report.md").is_file()
