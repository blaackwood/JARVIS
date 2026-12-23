import { mergeMemorySnapshots, mergeAppStateSnapshots, syncMemoryReplica } from "../src/memory_sync.js";
import test from "node:test";
import assert from "node:assert/strict";
import { parseTodo, serializeTodo, validId, calendarIdFromPath, resourceInfo, discoveryRootProps, isPrincipalDiscoveryPath, principalProps, principalMissingPropstat, profileXml, bearerOk } from "../src/index.js";

test("parses a timed VTODO and preserves the Brazil timezone", () => {
  const ics = [
    "BEGIN:VCALENDAR", "BEGIN:VTODO", "UID:reminder-001",
    "SUMMARY:Call the dentist", "DUE;TZID=America/Sao_Paulo:20261120T120000",
    "STATUS:NEEDS-ACTION", "DESCRIPTION:Bring\\, documents",
    "END:VTODO", "END:VCALENDAR"
  ].join("\r\n");
  const item = parseTodo(ics, "reminder-001", "UTC");
  assert.equal(item.message, "Call the dentist");
  assert.equal(item.status, "open");
  assert.equal(item.description, "Bring, documents");
  assert.ok(Math.abs(item.due_ts - Date.parse("2026-11-20T15:00:00Z") / 1000) < 1);
  assert.equal(item.date_only, false);
});

test("parses all-day VTODO dates without inventing a time", () => {
  const ics = [
    "BEGIN:VCALENDAR", "BEGIN:VTODO", "UID:all-day-1",
    "SUMMARY:Birthday", "DUE;VALUE=DATE:20261201",
    "STATUS:NEEDS-ACTION", "END:VTODO", "END:VCALENDAR"
  ].join("\r\n");
  const item = parseTodo(ics, "all-day-1", "America/Sao_Paulo");
  assert.equal(item.due_ts, null);
  assert.equal(item.due_raw, "20261201");
  assert.equal(item.date_only, true);
});

test("maps completed and cancelled states and safely escapes text", () => {
  const done = parseTodo([
    "BEGIN:VCALENDAR", "BEGIN:VTODO", "UID:done-1",
    "SUMMARY:Review\\, report", "STATUS:COMPLETED",
    "END:VTODO", "END:VCALENDAR"
  ].join("\r\n"), "done-1", "UTC");
  assert.equal(done.status, "done");
  assert.equal(done.message, "Review, report");
  const cancelled = parseTodo([
    "BEGIN:VCALENDAR", "BEGIN:VTODO", "UID:cancel-1",
    "SUMMARY:Old", "STATUS:CANCELLED",
    "END:VTODO", "END:VCALENDAR"
  ].join("\r\n"), "cancel-1", "UTC");
  assert.equal(cancelled.status, "cancelled");
});

test("serializes date-only reminders without assigning a clock time", () => {
  const ics = serializeTodo({
    id: "all-day-2", message: "Holiday", status: "open",
    due_ts: null, due_raw: "20261225", date_only: true, updated_at: 1790000000
  });
  assert.match(ics, /DUE;VALUE=DATE:20261225/);
  assert.doesNotMatch(ics, /DUE:\\d{8}T/);
});

test("restricts CalDAV resource identifiers", () => {
  assert.equal(validId("reminder_123-abc"), "reminder_123-abc");
  assert.equal(validId("phone.user@example.com"), "phone.user@example.com");
  assert.equal(validId("../outside"), "");
  assert.equal(validId(""), "");
});

test("publishes the CalDAV principal address and absolute calendar home", () => {
  const props = principalProps();
  assert.match(props, /<c:calendar-user-address-set><d:href>\/dav\/principals\/jarvis\//);
  assert.match(props, /<c:calendar-home-set><d:href>\/dav\/calendars\/jarvis\//);
});

test("returns explicit 404 propstat for unsupported principal properties", () => {
  const body = `<?xml version="1.0"?>
    <d:propfind xmlns:d="DAV:" xmlns:c="urn:ietf:params:xml:ns:caldav"
      xmlns:cs="http://calendarserver.org/ns/">
      <d:prop><c:calendar-user-address-set/><c:schedule-inbox-URL/>
        <c:schedule-outbox-URL/><cs:dropbox-home-URL/><d:resource-id/>
      </d:prop>
    </d:propfind>`;
  const missing = principalMissingPropstat(body);
  assert.match(missing, /HTTP\/1\.1 404 Not Found/);
  assert.match(missing, /<c:schedule-inbox-URL\/>/);
  assert.match(missing, /<c:schedule-outbox-URL\/>/);
  assert.match(missing, /<x:dropbox-home-URL xmlns:x="http:\/\/calendarserver\.org\/ns\/"\/>/);
  assert.doesNotMatch(missing, /calendar-user-address-set/);
  assert.doesNotMatch(missing, /resource-id/);
});

 
test("profile leaves PrincipalURL unset so iOS uses CalDAV discovery", () => {
  const profile = profileXml("jarvis-reminders.example.workers.dev");
  assert.match(profile, /<key>CalDAVHostName<\/key>/);
  assert.match(profile, /<key>CalDAVUseSSL<\/key><true\/>/);
  assert.doesNotMatch(profile, /CalDAVPrincipalURL/);
});

 
test("advertises the DAV root principal URL for discovery", () => {
  const props = discoveryRootProps();
  assert.match(props, /<d:current-user-principal><d:href>\/dav\/principals\/jarvis\//);
  assert.match(props, /<d:principal-URL><d:href>\/dav\/principals\/jarvis\//);
});

test("recognizes Apple CalDAV principal discovery aliases", () => {
  assert.equal(isPrincipalDiscoveryPath("/principals/"), true);
  assert.equal(isPrincipalDiscoveryPath("/calendar/dav/jarvis/user/"), true);
  assert.equal(isPrincipalDiscoveryPath("/dav/principals/jarvis/"), true);
  assert.equal(isPrincipalDiscoveryPath("/not-a-principal/"), false);
});

 
test("routes custom list collection paths and VTODO resources", () => {
  assert.equal(calendarIdFromPath("/dav/calendars/jarvis/Lembretes/"), "Lembretes");
  assert.equal(calendarIdFromPath("/dav/calendars/jarvis/JARVIS/"), "JARVIS");
  assert.equal(calendarIdFromPath("/dav/calendars/jarvis/"), "");
  assert.deepEqual(resourceInfo("/dav/calendars/jarvis/Lembretes/tests-jarvis.ics"), {
    calendarId: "Lembretes",
    id: "tests-jarvis"
  });
  assert.equal(resourceInfo("/dav/calendars/jarvis/Lembretes/../outside.ics"), null);
});



test("memory sync: empty second device cannot erase first device memory", () => {
  const mac = {identity:{name:{value:"Gabriel"}},preferences:{},projects:{},relationships:{},wishes:{},notes:{},sessions:[],conflicts:[],monitors:{}};
  const empty = {identity:{},preferences:{},projects:{},relationships:{},wishes:{},notes:{},sessions:[],conflicts:[],monitors:{}};
  const seeded = mergeMemorySnapshots(null, null, mac);
  const windows = mergeMemorySnapshots(seeded.memory, null, empty);
  assert.equal(windows.memory.identity.name.value, "Gabriel");
});

test("memory sync: concurrent edits create a conflict without overwriting canonical value", () => {
  const base = {identity:{city:{value:"Piedade"}},preferences:{},projects:{},relationships:{},wishes:{},notes:{},sessions:[],conflicts:[],monitors:{}};
  const mac = structuredClone(base), windows = structuredClone(base);
  mac.identity.city = {value:"Sorocaba"};
  windows.identity.city = {value:"Campinas"};
  const first = mergeMemorySnapshots(base, base, mac);
  const second = mergeMemorySnapshots(first.memory, base, windows);
  assert.equal(second.memory.identity.city.value, "Sorocaba");
  assert.equal(second.memory.conflicts.length, 1);
  assert.equal(second.memory.conflicts[0].proposed_value, "Campinas");
});

test("memory sync: conflict resolution propagates to another desktop", () => {
  const pending = {id:"conf-123",category:"identity",key:"city",existing_value:"Sorocaba",proposed_value:"Campinas",status:"pending"};
  const base = {identity:{city:{value:"Sorocaba"}},preferences:{},projects:{},relationships:{},wishes:{},notes:{},sessions:[],conflicts:[pending],monitors:{}};
  const mac = structuredClone(base);
  mac.conflicts[0].status = "accepted_new";
  const changed = mergeMemorySnapshots(base, base, mac);
  const windows = mergeMemorySnapshots(changed.memory, base, base);
  assert.equal(windows.memory.conflicts[0].status, "accepted_new");
});

test("memory sync: project notes merge as append-only context", () => {
  const base = {identity:{},preferences:{},projects:{},relationships:{},wishes:{},notes:{},sessions:[],conflicts:[],monitors:{}};
  const projects = [{name:"Rank Estudos",status:"Active",decisions:["Keep free"],next_steps:[],blockers:[],notes:[]}];
  const seeded = mergeMemorySnapshots(null, null, base, [], [], projects);
  const updated = structuredClone(seeded.projects);
  updated[0].next_steps.push("Add memory sync");
  const result = mergeMemorySnapshots(seeded.memory, seeded.memory, base, seeded.projects, seeded.projects, updated);
  assert.ok(result.projects[0].next_steps.includes("Add memory sync"));
});


test("memory sync: repeated sync does not duplicate the same pending conflict", () => {
  const base = {identity:{city:{value:"Piedade"}},preferences:{},projects:{},relationships:{},wishes:{},notes:{},sessions:[],conflicts:[],monitors:{}};
  const mac = structuredClone(base), windows = structuredClone(base);
  mac.identity.city = {value:"Sorocaba"};
  windows.identity.city = {value:"Campinas"};
  const first = mergeMemorySnapshots(base, base, mac);
  const second = mergeMemorySnapshots(first.memory, base, windows);
  const retry = mergeMemorySnapshots(second.memory, base, windows);
  assert.equal(second.memory.conflicts.length, 1);
  assert.equal(retry.memory.conflicts.length, 1);
  assert.equal(retry.memory.conflicts[0].id, second.memory.conflicts[0].id);
});


test("memory sync: preserves complete session history when a second desktop first connects", () => {
  const sessions = Array.from({length: 240}, (_, index) => ({id:"session-" + index, summary:"history " + index}));
  const mac = {identity:{},preferences:{},projects:{},relationships:{},wishes:{},notes:{},sessions,conflicts:[],monitors:{}};
  const empty = {identity:{},preferences:{},projects:{},relationships:{},wishes:{},notes:{},sessions:[],conflicts:[],monitors:{}};
  const seeded = mergeMemorySnapshots(null, null, mac);
  const windows = mergeMemorySnapshots(seeded.memory, null, empty);
  assert.equal(windows.memory.sessions.length, 240);
  assert.equal(windows.memory.sessions[0].id, "session-0");
  assert.equal(windows.memory.sessions[239].id, "session-239");
});


test("app-state sync: empty second device cannot erase Mac routines, settings or tasks", () => {
  const mac = {
    version: 1,
    settings: {assistant_name: "JARVIS", hud_style: "core"},
    routines: {meta: {quiet_hours: "23:00-07:00"}, items: {"routine:r1": {id: "r1", name: "Morning"}}},
    tasks: {"t123.json": {encoding: "gzip+base64", data: "abc"}},
    history: [{timestamp: "2026-12-23T10:00:00Z", text: "hello"}],
    files: {}
  };
  const empty = {version: 1, settings: {}, routines: {meta: {}, items: {}},
    tasks: {}, history: [], files: {}};
  const seeded = mergeAppStateSnapshots(null, null, mac);
  const windows = mergeAppStateSnapshots(seeded.app_state, null, empty);
  assert.deepEqual(windows.app_state.settings, mac.settings);
  assert.deepEqual(windows.app_state.routines, mac.routines);
  assert.deepEqual(windows.app_state.tasks, mac.tasks);
  assert.equal(windows.app_state.history.length, 1);
});

test("app-state sync: independent tasks and history merge, same setting conflicts safely", () => {
  const base = {
    version: 1,
    settings: {hud_style: "face"},
    routines: {meta: {}, items: {"routine:r1": {id: "r1", name: "Morning"}}},
    tasks: {"t-shared.json": {encoding: "gzip+base64", data: "base"}},
    history: [{timestamp: "2026-12-20T10:00:00Z", text: "old"}],
    files: {}
  };
  const mac = structuredClone(base);
  const windows = structuredClone(base);
  mac.settings.hud_style = "core";
  mac.tasks["t-mac.json"] = {encoding: "gzip+base64", data: "mac"};
  mac.history.push({timestamp: "2026-12-21T10:00:00Z", text: "from Mac"});
  windows.settings.hud_style = "neon";
  windows.tasks["t-win.json"] = {encoding: "gzip+base64", data: "win"};
  windows.history.push({timestamp: "2026-12-22T10:00:00Z", text: "from Windows"});
  const first = mergeAppStateSnapshots(base, base, mac);
  const second = mergeAppStateSnapshots(first.app_state, base, windows);
  assert.equal(second.app_state.settings.hud_style, "core");
  assert.ok(second.app_state.tasks["t-mac.json"]);
  assert.ok(second.app_state.tasks["t-win.json"]);
  assert.deepEqual(second.app_state.history.map(x => x.text), ["old", "from Mac", "from Windows"]);
  assert.equal(second.app_state.conflicts.length, 1);
  assert.equal(second.app_state.conflicts[0].path, "settings.hud_style");
});

test("app-state sync: clients on old protocol do not erase existing cloud state", () => {
  const current = {version: 1, settings: {hud_style: "core"}, routines: {meta: {}, items: {}},
    tasks: {}, history: [], files: {}, conflicts: []};
  const result = mergeAppStateSnapshots(current, current, undefined);
  assert.deepEqual(result.app_state, current);
  assert.equal(result.changed, false);
});


test("memory sync replica writes a canonical snapshot with D1 timestamps", async () => {
  const db = {
    prepare(sql) {
      return {
        sql,
        bind(...args) { this.args = args; return this; },
        async run() { return { success: true }; },
        async first() { return null; }
      };
    },
    async batch() {
      return [{ meta: { changes: 1 } }, { meta: { changes: 1 } }];
    }
  };
  const result = await syncMemoryReplica(db, {
    device_id: "mac-device-0123456789abcdef",
    memory: {
      identity: {}, preferences: {}, projects: {}, relationships: {},
      wishes: {}, notes: {}, sessions: [], conflicts: [], monitors: {}
    },
    projects: [],
    app_state: {
      version: 1, settings: {}, routines: { meta: {}, items: {} },
      tasks: {}, history: [], files: {}, conflicts: []
    }
  });
  assert.equal(result.ok, true);
  assert.equal(result.device_id, "mac-device-0123456789abcdef");
  assert.equal(typeof result.memory, "object");
  assert.equal(result.app_state.version, 1);
});

test("Worker API accepts the existing admin token and a separate Windows token", () => {
  const request = (token) => ({headers: {get: (name) => name === "Authorization" ? ("Bearer " + token) : null}});
  const env = {JARVIS_ADMIN_TOKEN: "a".repeat(64), JARVIS_WINDOWS_TOKEN: "b".repeat(64)};
  assert.equal(bearerOk(request("a".repeat(64)), env), true);
  assert.equal(bearerOk(request("b".repeat(64)), env), true);
  assert.equal(bearerOk(request("c".repeat(64)), env), false);
  assert.equal(bearerOk(request("short"), env), false);
});
