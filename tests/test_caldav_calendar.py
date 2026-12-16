from __future__ import annotations

from datetime import datetime, timezone

import pytest

from core.intelligence.caldav_calendar import (
    CalDAVCalendarClient,
    CalDAVCalendarError,
    _parse_vevents,
    _validate_url,
)


ICS = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:planning-1@example.test
DTSTART;TZID=America/Toronto:20261217T090000
DTEND;TZID=America/Toronto:20261217T100000
SUMMARY:Planning\\, review
LOCATION:Room 3
STATUS:CONFIRMED
END:VEVENT
BEGIN:VEVENT
UID:holiday-1@example.test
DTSTART;VALUE=DATE:20261218
DTEND;VALUE=DATE:20261219
SUMMARY:Holiday
END:VEVENT
BEGIN:VEVENT
UID:cancelled-1@example.test
DTSTART:20261219T120000Z
SUMMARY:Cancelled event
STATUS:CANCELLED
END:VEVENT
END:VCALENDAR
"""


def test_ical_parser_extracts_timed_all_day_and_escaped_fields():
    events = _parse_vevents(ICS)
    assert len(events) == 2
    timed, all_day = events
    assert timed["uid"] == "planning-1@example.test"
    assert timed["summary"] == "Planning, review"
    assert timed["location"] == "Room 3"
    assert timed["all_day"] is False
    assert timed["start"].startswith("2026-12-17T09:00:00")
    assert timed["end"].startswith("2026-12-17T10:00:00")
    assert all_day["summary"] == "Holiday"
    assert all_day["start"] == "2026-12-18"
    assert all_day["all_day"] is True


def test_caldav_url_requires_tls_for_remote_hosts():
    assert _validate_url("https://calendar.example.test/caldav/home/") == "https://calendar.example.test/caldav/home"
    with pytest.raises(CalDAVCalendarError):
        _validate_url("http://calendar.example.test/caldav/home")
    with pytest.raises(CalDAVCalendarError):
        _validate_url("https://user:password@calendar.example.test/home")


def test_client_status_does_not_expose_credentials_or_store_them():
    client = CalDAVCalendarClient(
        "https://calendar.example.test/home/",
        "test-user",
        "not-a-real-password",
    )
    status = client.status()
    assert status == {"configured": True, "provider": "CalDAV", "message": ""}
    assert "not-a-real-password" not in str(status)


def test_unconfigured_calendar_fails_closed():
    client = CalDAVCalendarClient("", "", "")
    assert client.status()["configured"] is False
    with pytest.raises(CalDAVCalendarError):
        client.list_events("2026-12-17T00:00:00Z", "2026-12-18T00:00:00Z")


def test_event_lookup_uses_read_only_report_and_parses_events():
    xml = (
        '<?xml version="1.0" encoding="utf-8"?>'
        '<d:multistatus xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
        '<d:response><d:propstat><d:prop><c:calendar-data>'
        + ICS.replace("&", "&amp;")
        + '</c:calendar-data></d:prop></d:propstat></d:response></d:multistatus>'
    ).encode("utf-8")

    class Response:
        status_code = 207
        content = xml

    calls = []

    def request(method, url, **kwargs):
        calls.append((method, url, kwargs))
        return Response()

    client = CalDAVCalendarClient(
        "https://calendar.example.test/caldav/home/",
        "test-user",
        "not-a-real-password",
        request_fn=request,
    )
    events = client.list_events(
        "2026-12-17T00:00:00Z",
        "2026-12-20T00:00:00Z",
        limit=10,
    )

    assert len(events) == 2
    assert calls[0][0] == "REPORT"
    assert calls[0][1] == "https://calendar.example.test/caldav/home"
    assert calls[0][2]["allow_redirects"] is False
    assert calls[0][2]["headers"]["Depth"] == "1"
    assert b"calendar-query" in calls[0][2]["data"]
    assert calls[0][2]["auth"] == ("test-user", "not-a-real-password")


def test_calendar_query_rejects_bad_or_excessive_ranges_before_network():
    calls = []
    client = CalDAVCalendarClient(
        "https://calendar.example.test/home",
        "test-user",
        "password",
        request_fn=lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    with pytest.raises(CalDAVCalendarError):
        client.list_events("not-a-date", "2026-12-18")
    with pytest.raises(CalDAVCalendarError):
        client.list_events("2026-12-17", "2028-01-01")
    with pytest.raises(CalDAVCalendarError):
        client.list_events("2026-12-18", "2026-12-17")
    assert calls == []


def test_redirect_is_not_followed_to_protect_calendar_credentials():
    class RedirectResponse:
        status_code = 302
        content = b""

    calls = []
    client = CalDAVCalendarClient(
        "https://calendar.example.test/home",
        "test-user",
        "password",
        request_fn=lambda *args, **kwargs: RedirectResponse(),
    )
    with pytest.raises(CalDAVCalendarError, match="final HTTPS"):
        client.list_events("2026-12-17", "2026-12-18")
