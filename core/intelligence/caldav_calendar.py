"""Read-only CalDAV VEVENT client for Mission Commander.

The configured URL must point directly to one calendar collection. Credentials
are read only from the process environment; this adapter never writes calendar
objects and never exposes event descriptions or account credentials.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests


_DAV_NS = "DAV:"
_CALDAV_NS = "urn:ietf:params:xml:ns:caldav"
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
_DATE_RE = re.compile(r"^\d{8}$")


class CalDAVCalendarError(RuntimeError):
    pass


def _validate_url(raw: str) -> str:
    raw = str(raw or "").strip().rstrip("/")
    parsed = urlsplit(raw)
    if parsed.scheme not in {"https", "http"} or not parsed.hostname:
        raise CalDAVCalendarError("JARVIS_CALDAV_URL must be an HTTPS CalDAV calendar-collection URL.")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise CalDAVCalendarError("The CalDAV URL must not contain credentials, query parameters or a fragment.")
    if parsed.scheme == "http":
        host = parsed.hostname.casefold()
        local = host == "localhost" or host.endswith(".local")
        try:
            ip = ipaddress.ip_address(host)
            local = local or ip.is_private or ip.is_loopback or ip.is_link_local
        except ValueError:
            pass
        if not local:
            raise CalDAVCalendarError("Remote CalDAV connections require HTTPS.")
    return raw


def _parse_range_value(value: str, field: str) -> datetime:
    raw = str(value or "").strip()
    if not raw or len(raw) > 80:
        raise CalDAVCalendarError(f"{field} must be an ISO date or datetime.")
    try:
        if _DATE_RE.fullmatch(raw):
            dt = datetime.strptime(raw, "%Y%m%d")
        else:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise CalDAVCalendarError(f"{field} must be an ISO date or datetime.") from None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt


def _utc_ical(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _ical_unescape(value: str) -> str:
    out = []
    escaped = False
    for char in value:
        if escaped:
            out.append("\n" if char in "nN" else char)
            escaped = False
        elif char == "\\":
            escaped = True
        else:
            out.append(char)
    if escaped:
        out.append("\\")
    return "".join(out)


def _unfold_ical(raw: str) -> list[str]:
    lines: list[str] = []
    for line in str(raw or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.startswith((" ", "\t")) and lines:
            lines[-1] += line[1:]
        elif line:
            lines.append(line)
    return lines


def _parse_ical_time(value: str, params: dict) -> tuple[str | None, bool]:
    raw = str(value or "").strip()
    if not raw:
        return None, False
    if params.get("VALUE", "").upper() == "DATE" or _DATE_RE.fullmatch(raw):
        try:
            parsed_date = datetime.strptime(raw, "%Y%m%d").date()
            return parsed_date.isoformat(), True
        except ValueError:
            return None, True

    normalized = raw.replace("-", "").replace(":", "")
    try:
        if normalized.endswith("Z"):
            dt = datetime.strptime(normalized, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
        elif len(normalized) == 13:
            dt = datetime.strptime(normalized, "%Y%m%dT%H%M")
        else:
            dt = datetime.strptime(normalized[:15], "%Y%m%dT%H%M%S")
        if dt.tzinfo is None:
            zone = params.get("TZID")
            if zone:
                try:
                    dt = dt.replace(tzinfo=ZoneInfo(zone))
                except Exception:
                    return None, False
            else:
                dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    except ValueError:
        return None, False
    return dt.isoformat(), False


def _parse_vevents(ics: str) -> list[dict]:
    events: list[dict] = []
    active = False
    props: dict[str, tuple[str, dict]] = {}
    for line in _unfold_ical(ics):
        upper = line.upper()
        if upper == "BEGIN:VEVENT":
            active, props = True, {}
            continue
        if upper == "END:VEVENT":
            if active:
                start_row = props.get("DTSTART")
                end_row = props.get("DTEND")
                summary_row = props.get("SUMMARY")
                if start_row and summary_row:
                    start, all_day = _parse_ical_time(*start_row)
                    end = _parse_ical_time(*end_row)[0] if end_row else None
                    status = _ical_unescape(props.get("STATUS", ("", {}))[0]).upper()
                    if start and status != "CANCELLED":
                        events.append({
                            "uid": _ical_unescape(props.get("UID", ("", {}))[0])[:200],
                            "summary": _ical_unescape(summary_row[0])[:240],
                            "start": start,
                            "end": end,
                            "all_day": all_day,
                            "location": _ical_unescape(props.get("LOCATION", ("", {}))[0])[:240],
                            "recurrence_id": props.get("RECURRENCE-ID", ("", {}))[0][:80],
                            "status": status or "CONFIRMED",
                        })
            active = False
            props = {}
            continue
        if not active or ":" not in line:
            continue
        left, value = line.split(":", 1)
        chunks = left.split(";")
        name = chunks[0].upper()
        params = {}
        for chunk in chunks[1:]:
            if "=" in chunk:
                key, item = chunk.split("=", 1)
                params[key.upper()] = item.strip('"')
        if name not in props:
            props[name] = (value, params)
    return events


class CalDAVCalendarClient:
    def __init__(self, calendar_url: str | None = None, username: str | None = None,
                 password: str | None = None, timeout: float = 12.0, request_fn=None):
        raw_url = calendar_url if calendar_url is not None else os.environ.get("JARVIS_CALDAV_URL", "")
        self.calendar_url = _validate_url(raw_url) if raw_url else ""
        self.username = username if username is not None else os.environ.get("JARVIS_CALDAV_USERNAME", "")
        self.password = password if password is not None else os.environ.get("JARVIS_CALDAV_PASSWORD", "")
        self.timeout = max(2.0, min(30.0, float(timeout)))
        self._request = request_fn or requests.request

    @property
    def configured(self) -> bool:
        return bool(self.calendar_url and self.username and self.password)

    def status(self) -> dict:
        return {
            "configured": self.configured,
            "provider": "CalDAV",
            "message": "" if self.configured else (
                "Set JARVIS_CALDAV_URL, JARVIS_CALDAV_USERNAME and JARVIS_CALDAV_PASSWORD "
                "in the JARVIS process environment, then restart JARVIS."
            ),
        }

    def list_events(self, start: str, end: str, limit: int = 50) -> list[dict]:
        if not self.configured:
            raise CalDAVCalendarError("CalDAV is not configured. Set its URL, username and password in the process environment.")
        start_dt = _parse_range_value(start, "start")
        end_dt = _parse_range_value(end, "end")
        if end_dt <= start_dt:
            raise CalDAVCalendarError("end must be later than start.")
        if end_dt - start_dt > timedelta(days=366):
            raise CalDAVCalendarError("A calendar query is limited to a 366-day range.")
        limit = max(1, min(100, int(limit)))
        range_start, range_end = _utc_ical(start_dt), _utc_ical(end_dt)
        body = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<c:calendar-query xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav">'
            '<d:prop><d:getetag/><c:calendar-data>'
            f'<c:expand start="{range_start}" end="{range_end}"/>'
            '</c:calendar-data></d:prop>'
            '<c:filter><c:comp-filter name="VCALENDAR">'
            '<c:comp-filter name="VEVENT">'
            f'<c:time-range start="{range_start}" end="{range_end}"/>'
            '</c:comp-filter></c:comp-filter></c:filter></c:calendar-query>'
        )
        try:
            response = self._request(
                "REPORT", self.calendar_url, data=body.encode("utf-8"),
                headers={"Depth": "1", "Content-Type": "application/xml; charset=utf-8",
                         "Accept": "application/xml"},
                auth=(self.username, self.password), timeout=self.timeout,
                allow_redirects=False,
            )
        except requests.Timeout:
            raise CalDAVCalendarError("CalDAV calendar request timed out.") from None
        except requests.RequestException as exc:
            raise CalDAVCalendarError(f"Could not connect to CalDAV ({type(exc).__name__}).") from None
        if response.status_code in {301, 302, 307, 308}:
            raise CalDAVCalendarError("CalDAV redirected the request; configure the final HTTPS calendar-collection URL.")
        if response.status_code not in {207, 200}:
            raise CalDAVCalendarError(f"CalDAV returned HTTP {response.status_code}.")
        raw = response.content or b""
        if len(raw) > MAX_RESPONSE_BYTES:
            raise CalDAVCalendarError("CalDAV response exceeds the 5 MB safety limit.")
        try:
            root = ET.fromstring(raw)
        except ET.ParseError:
            raise CalDAVCalendarError("CalDAV returned invalid XML.") from None

        payloads = []
        for node in root.iter():
            if node.tag.rsplit("}", 1)[-1] == "calendar-data" and node.text:
                payloads.extend(_parse_vevents(node.text))
        unique = {}
        for item in payloads:
            key = (str(item.get("uid") or "") + "|" + str(item.get("recurrence_id") or ""))
            if key == "|":
                key = json.dumps(item, sort_keys=True, ensure_ascii=False)
            unique[key] = item
        events = sorted(
            unique.values(),
            key=lambda item: _parse_range_value(item["start"], "start").astimezone(timezone.utc),
        )
        return events[:limit]


__all__ = ["CalDAVCalendarClient", "CalDAVCalendarError", "_parse_vevents"]
