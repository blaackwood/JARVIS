import hashlib
import json
import threading
from pathlib import Path

import pytest

from core import cloud


def test_mobile_pairing_stores_only_a_hash_and_issues_scoped_credentials(tmp_path):
    state = cloud.CloudState(tmp_path)
    paired = state.register_mobile_device(" Gabriel's iPhone ", "ios")

    assert paired["name"] == "Gabriel's iPhone"
    assert paired["platform"] == "ios"
    assert state.authenticate_mobile_device(paired["device_token"]) == {
        "id": paired["device_id"],
        "name": "Gabriel's iPhone",
        "platform": "ios",
    }

    stored = json.loads((tmp_path / "mobile_devices.json").read_text(encoding="utf-8"))
    saved = stored[paired["device_id"]]
    assert saved["token_sha256"] == hashlib.sha256(
        paired["device_token"].encode("utf-8")
    ).hexdigest()
    assert paired["device_token"] not in json.dumps(stored)


def test_mobile_api_authentication_separates_phone_and_admin_permissions(tmp_path):
    state = cloud.CloudState(tmp_path)
    paired = state.register_mobile_device("iPhone", "ios")
    root_secret = "root-secret-that-is-long-enough"

    device = cloud.authenticate_api_request(
        state, "mobile/chat", mobile_token=paired["device_token"], admin_secret=root_secret
    )
    assert device["id"] == paired["device_id"]

    with pytest.raises(cloud.LinkError) as exc:
        cloud.authenticate_api_request(
            state, "mobile/register",
            authorization=f"Bearer {paired['device_token']}",
            admin_secret=root_secret,
        )
    assert exc.value.status == 401

    with pytest.raises(cloud.LinkError) as exc:
        cloud.authenticate_api_request(
            state, "mobile/chat",
            authorization=f"Bearer {root_secret}",
            admin_secret=root_secret,
        )
    assert exc.value.status == 401

    assert cloud.authenticate_api_request(
        state, "mobile/register",
        authorization=f"Bearer {root_secret}",
        admin_secret=root_secret,
    ) is None


def test_revoking_a_mobile_device_immediately_invalidates_its_token(tmp_path):
    state = cloud.CloudState(tmp_path)
    paired = state.register_mobile_device("iPhone", "ios")
    assert state.authenticate_mobile_device(paired["device_token"]) is not None

    assert state.revoke_mobile_device(paired["device_id"]) is True
    assert state.authenticate_mobile_device(paired["device_token"]) is None
    assert state.revoke_mobile_device(paired["device_id"]) is False


def test_mobile_device_registry_enforces_platform_and_device_limit(tmp_path, monkeypatch):
    state = cloud.CloudState(tmp_path)
    with pytest.raises(ValueError, match="unsupported mobile platform"):
        state.register_mobile_device("Invalid", "windows")

    monkeypatch.setattr(cloud, "MAX_MOBILE_DEVICES", 1)
    state.register_mobile_device("First", "ios")
    with pytest.raises(ValueError, match="at most 1 mobile devices"):
        state.register_mobile_device("Second", "ios")


def test_mobile_events_are_sequenced_and_isolated_per_device(tmp_path):
    state = cloud.CloudState(tmp_path)

    first = state.add_mobile_event("device-a", "Computer finished.", "computer_output")
    second = state.add_mobile_event("device-a", "Computer is online.", "computer_status")
    other = state.add_mobile_event("device-b", "Private to device B.")

    assert (first["seq"], second["seq"], other["seq"]) == (1, 2, 1)
    rows, sequence = state.mobile_events_after("device-a", 1)
    assert sequence == 2
    assert [row["text"] for row in rows] == ["Computer is online."]
    assert state.mobile_events_after("device-b", 0)[0][0]["text"] == "Private to device B."


def test_mobile_chat_persists_a_separate_conversation_for_each_device(tmp_path):
    class FakeBrain:
        def run(self, turns, user_text, *, ctx, tools=True, on_text=None):
            assert tools is True
            assert ctx["origin"] == "mobile"
            turns = list(turns) + [
                {"role": "user", "text": user_text},
                {"role": "model", "text": f"Reply to: {user_text}", "calls": []},
            ]
            return f"Reply to: {user_text}", turns

    runtime = cloud.Runtime.__new__(cloud.Runtime)
    runtime.state = cloud.CloudState(tmp_path)
    runtime.brain = FakeBrain()
    runtime._mobile_chat_locks = {}
    runtime._mobile_chat_locks_guard = threading.Lock()

    first = runtime.mobile_chat("device-a", "Hello JARVIS")
    second = runtime.mobile_chat("device-b", "Private question")
    again = runtime.mobile_chat("device-a", "One more thing")

    assert first["reply"] == "Reply to: Hello JARVIS"
    assert [m["role"] for m in first["messages"]] == ["user", "assistant"]
    assert len(second["messages"]) == 2
    assert len(again["messages"]) == 4
    assert all("Private question" not in m["text"] for m in again["messages"])
    assert runtime.mobile_history("device-b")["messages"][0]["text"] == "Private question"


def test_mobile_chat_rejects_empty_or_oversized_messages(tmp_path):
    runtime = cloud.Runtime.__new__(cloud.Runtime)
    runtime.state = cloud.CloudState(tmp_path)
    runtime.brain = object()
    runtime._mobile_chat_locks = {}
    runtime._mobile_chat_locks_guard = threading.Lock()

    with pytest.raises(ValueError, match="device_id and message are required"):
        runtime.mobile_chat("device-a", "   ")
    with pytest.raises(ValueError, match="maximum 10,000"):
        runtime.mobile_chat("device-a", "x" * 10_001)


def test_mobile_background_job_results_return_to_the_originating_device(tmp_path):
    class QuietTelegram:
        def reply(self, *args, **kwargs):
            raise AssertionError("mobile-originated work must not depend on Telegram")

    runtime = cloud.Runtime.__new__(cloud.Runtime)
    runtime.state = cloud.CloudState(tmp_path)
    runtime.telegram = QuietTelegram()
    runtime._progress = {}
    runtime.log = lambda *_: None

    task = {
        "id": "job-mobile-1",
        "task": "Research a topic",
        "status": "done",
        "result": "The research is complete.",
        "cloud": {"chat": None, "notify": "phone", "mobile_device_id": "device-a"},
    }
    runtime._task_event("done", task, "")

    events, sequence = runtime.state.mobile_events_after("device-a", 0)
    assert sequence == 1
    assert events[0]["kind"] == "job_done"
    assert events[0]["text"] == "The research is complete."
    assert runtime.state.mobile_events_after("device-b", 0)[0] == []

def test_scheduled_reminders_are_delivered_to_the_originating_iphone(tmp_path):
    class QuietTelegram:
        def send_markup(self, *args, **kwargs):
            raise AssertionError("mobile reminders must not depend on Telegram")

    runtime = cloud.Runtime.__new__(cloud.Runtime)
    runtime.state = cloud.CloudState(tmp_path)
    runtime.telegram = QuietTelegram()
    runtime.log = lambda *_: None

    runtime.fire_reminder(
        "Take a break and stretch.",
        chat=None,
        reminder_id="reminder-1",
        mobile_device_id="device-a",
    )

    events, sequence = runtime.state.mobile_events_after("device-a", 0)
    assert sequence == 1
    assert events[0]["kind"] == "reminder"
    assert events[0]["text"] == "Take a break and stretch."
    assert runtime.state.mobile_events_after("device-b", 0)[0] == []

def test_mobile_device_can_revoke_only_its_own_registration(tmp_path):
    state = cloud.CloudState(tmp_path)
    first = state.register_mobile_device("First iPhone", "ios")
    second = state.register_mobile_device("Second iPhone", "ios")

    first_identity = cloud.authenticate_api_request(
        state, "mobile/unpair", mobile_token=first["device_token"]
    )
    assert first_identity["id"] == first["device_id"]
    state.save_history(f"mobile:{first['device_id']}", [
        {"role": "user", "text": "private history"}
    ])
    state.add_mobile_event(first["device_id"], "private event")

    assert state.revoke_mobile_device(first_identity["id"]) is True
    assert state.authenticate_mobile_device(first["device_token"]) is None
    assert state.authenticate_mobile_device(second["device_token"]) is not None
    assert state.history(f"mobile:{first['device_id']}") == []
    assert state.mobile_events_after(first["device_id"], 0) == ([], 0)