const MAX_SNAPSHOT_BYTES = 1000000;
const DEFAULT_MEMORY = {
  identity: {}, preferences: {}, projects: {}, relationships: {}, wishes: {},
  notes: {}, sessions: [], conflicts: [], monitors: {}
};
const PROJECT_LISTS = ["decisions", "blockers", "next_steps", "notes"];

const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);
const clone = (value) => value === undefined ? undefined : JSON.parse(JSON.stringify(value));
const stable = (value) => {
  if (Array.isArray(value)) return "[" + value.map(stable).join(",") + "]";
  if (!isObject(value)) return JSON.stringify(value);
  return "{" + Object.keys(value).sort().map((key) => JSON.stringify(key) + ":" + stable(value[key])).join(",") + "}";
};
const same = (left, right) => stable(left) === stable(right);
const entryValue = (entry) => isObject(entry) ? String(entry.value || "").trim() : String(entry || "").trim();
const entrySource = (entry) => {
  const source = isObject(entry) && isObject(entry.provenance) ? entry.provenance.source : "";
  return typeof source === "string" && source ? source : "legacy_unknown";
};

function normalizeMemory(raw) {
  if (!isObject(raw)) throw new Error("Memory snapshot must be an object.");
  const result = clone(raw);
  for (const [key, fallback] of Object.entries(DEFAULT_MEMORY)) {
    if (!(key in result)) result[key] = clone(fallback);
    if (Array.isArray(fallback) ? !Array.isArray(result[key]) : !isObject(result[key])) {
      throw new Error("Invalid memory section: " + key);
    }
  }
  return result;
}
function hashText(value) {
  let left = 0x811c9dc5, right = 0x9e3779b9;
  for (let i = 0; i < value.length; i += 1) {
    const code = value.charCodeAt(i);
    left = Math.imul(left ^ code, 0x01000193) >>> 0;
    right = Math.imul(right ^ (code + i), 0x85ebca6b) >>> 0;
  }
  return left.toString(16).padStart(8, "0") + right.toString(16).padStart(8, "0");
}
function addConflict(memory, category, key, existing, proposed) {
  if (!Array.isArray(memory.conflicts)) memory.conflicts = [];
  const payload = {
    category: String(category), key: String(key),
    existing_value: entryValue(existing) || "[removed]",
    proposed_value: entryValue(proposed) || "[removed on another device]"
  };
  const fingerprint = stable(payload);
  const baseId = "conf-" + hashText(fingerprint);
  const list = memory.conflicts;
  const pending = list.find((item) => item?.id === baseId && item?.status === "pending");
  if (pending) return pending.id;
  const resolved = list.some((item) => item?.id === baseId);
  const id = resolved ? baseId + "-" + crypto.randomUUID().replace(/-/g, "").slice(0, 8) : baseId;
  list.push({
    id, ...payload,
    existing_source: entrySource(existing),
    proposed_source: entrySource(proposed),
    created_at: new Date().toISOString(), status: "pending"
  });
  memory.conflicts = list.slice(-200);
  return id;
}

function mergeAppendOnly(current, baseline, incoming) {
  const result = Array.isArray(current) ? clone(current) : [];
  const before = Array.isArray(baseline) ? baseline : [];
  const after = Array.isArray(incoming) ? incoming : [];
  const additions = baseline === null ? after : after.filter((item) => !before.some((old) => same(item, old)));
  for (const item of additions) if (!result.some((old) => same(item, old))) result.push(clone(item));
  return result.slice(-200);
}
function mergeConflicts(current, baseline, incoming) {
  const before = new Map((Array.isArray(baseline) ? baseline : []).map((item, i) => [String(item?.id || "raw-" + i), item]));
  const after = new Map((Array.isArray(incoming) ? incoming : []).map((item, i) => [String(item?.id || "raw-" + i), item]));
  const result = new Map((Array.isArray(current) ? current : []).map((item, i) => [String(item?.id || "raw-" + i), clone(item)]));
  for (const key of new Set([...before.keys(), ...after.keys()])) {
    const baseItem = before.has(key) ? before.get(key) : undefined;
    const incomingItem = after.has(key) ? after.get(key) : undefined;
    const currentItem = result.has(key) ? result.get(key) : undefined;
    if (same(incomingItem, baseItem)) continue;
    if (same(currentItem, baseItem) || same(currentItem, incomingItem)) {
      if (incomingItem === undefined) result.delete(key);
      else result.set(key, clone(incomingItem));
    }
  }
  for (const [key, item] of after) if (!before.has(key) && !result.has(key)) result.set(key, clone(item));
  return [...result.values()].slice(-200);
}
function mergeMemory(currentSnapshot, baselineSnapshot, incomingSnapshot) {
  const incoming = normalizeMemory(incomingSnapshot);
  const current = currentSnapshot == null ? null : normalizeMemory(currentSnapshot);
  const baseline = baselineSnapshot == null ? null : normalizeMemory(baselineSnapshot);
  if (current === null) return {memory: incoming, changed: true, conflicts_added: 0};
  const merged = clone(current);
  let conflictsAdded = 0;
  const record = (category, key, existing, proposed) => {
    addConflict(merged, category, key, existing, proposed);
    conflictsAdded += 1;
  };
  merged.sessions = mergeAppendOnly(current.sessions, baseline?.sessions ?? null, incoming.sessions);
  merged.conflicts = mergeConflicts(current.conflicts, baseline?.conflicts ?? null, incoming.conflicts);
  const categories = new Set([...Object.keys(incoming), ...(baseline ? Object.keys(baseline) : [])]);
  categories.delete("sessions"); categories.delete("conflicts"); categories.delete("monitors");
  for (const category of categories) {
    const baseMap = baseline && isObject(baseline[category]) ? baseline[category] : {};
    const incomingMap = isObject(incoming[category]) ? incoming[category] : {};
    const currentMap = isObject(merged[category]) ? merged[category] : (merged[category] = {});
    const keys = new Set([...Object.keys(incomingMap), ...(baseline ? Object.keys(baseMap) : [])]);
    for (const key of keys) {
      const before = Object.prototype.hasOwnProperty.call(baseMap, key) ? baseMap[key] : undefined;
      const proposed = Object.prototype.hasOwnProperty.call(incomingMap, key) ? incomingMap[key] : undefined;
      const existing = Object.prototype.hasOwnProperty.call(currentMap, key) ? currentMap[key] : undefined;
      if (baseline === null) {
        if (proposed === undefined) continue;
        if (existing === undefined) currentMap[key] = clone(proposed);
        else if (!same(existing, proposed)) record(category, key, existing, proposed);
        continue;
      }
      if (same(proposed, before)) continue;
      if (same(existing, before) || same(existing, proposed)) {
        if (proposed === undefined) delete currentMap[key];
        else currentMap[key] = clone(proposed);
      } else {
        record(category, key, existing, proposed);
      }
    }
  }
  return {memory: merged, changed: !same(current, merged), conflicts_added: conflictsAdded};
}
function projectMap(projects) {
  return new Map((Array.isArray(projects) ? projects : [])
    .filter((item) => isObject(item) && typeof item.name === "string" && item.name.trim())
    .map((item) => [item.name.trim().toLowerCase(), item]));
}
function mergeProjects(currentProjects, baselineProjects, incomingProjects, memory) {
  const current = projectMap(currentProjects), baseline = projectMap(baselineProjects), incoming = projectMap(incomingProjects);
  let changed = false;
  for (const [slug, proposal] of incoming) {
    const base = baseline.get(slug), existing = current.get(slug);
    if (!existing) {
      current.set(slug, clone(proposal));
      changed = true;
      continue;
    }
    const baseStatus = String(base?.status || ""), incomingStatus = String(proposal.status || ""), currentStatus = String(existing.status || "");
    if (incomingStatus && incomingStatus !== baseStatus && incomingStatus !== currentStatus) {
      if ((base && currentStatus === baseStatus) || (!base && !currentStatus)) {
        existing.status = incomingStatus;
        changed = true;
      } else {
        addConflict(memory, "projects", slug + ".status",
          {value: currentStatus, provenance: {source: "user_imported"}},
          {value: incomingStatus, provenance: {source: "user_imported"}});
        changed = true;
      }
    }
    for (const field of PROJECT_LISTS) {
      const before = Array.isArray(base?.[field]) ? base[field] : [];
      const after = Array.isArray(proposal[field]) ? proposal[field] : [];
      const additions = base ? after.filter((item) => !before.includes(item)) : after;
      const present = Array.isArray(existing[field]) ? existing[field] : (existing[field] = []);
      for (const item of additions) if (!present.includes(item)) {
        present.push(item);
        changed = true;
      }
      existing[field] = present.slice(-40);
    }
  }
  return {projects: [...current.values()], changed};
}
export function mergeMemorySnapshots(currentSnapshot, baselineSnapshot, incomingSnapshot,
                                     currentProjects = [], baselineProjects = [], incomingProjects = []) {
  const memoryResult = mergeMemory(currentSnapshot, baselineSnapshot, incomingSnapshot);
  const projectResult = mergeProjects(currentProjects, baselineProjects, incomingProjects, memoryResult.memory);
  return {
    memory: memoryResult.memory, projects: projectResult.projects,
    changed: memoryResult.changed || projectResult.changed,
    conflicts_added: memoryResult.conflicts_added
  };
}
export async function syncMemoryReplica(db, body) {
  if (!db || typeof db.prepare !== "function" || typeof db.batch !== "function") {
    throw new Error("D1 memory sync database is unavailable.");
  }
  const deviceId = String(body?.device_id || "");
  if (!/^[A-Za-z0-9_-]{16,64}$/.test(deviceId)) throw new Error("Invalid memory sync device ID.");
  if (!isObject(body?.memory)) throw new Error("Memory snapshot must be an object.");
  if (new TextEncoder().encode(JSON.stringify(body)).length > MAX_SNAPSHOT_BYTES) {
    throw new Error("Memory snapshot is too large.");
  }

  const now = nowSeconds();
  await db.prepare(
    "INSERT OR IGNORE INTO memory_sync_state (id, snapshot_json, updated_at, version) VALUES (1, ?, ?, 0)"
  ).bind(JSON.stringify({memory: null, projects: []}), now).run();

  // Optimistic transaction: only one concurrent device may publish against a
  // particular canonical version. A stale writer retries from the new version.
  for (let attempt = 0; attempt < 5; attempt += 1) {
    const [stateRow, deviceRow] = await Promise.all([
      db.prepare("SELECT snapshot_json, version FROM memory_sync_state WHERE id = 1").first(),
      db.prepare("SELECT snapshot_json FROM memory_sync_devices WHERE device_id = ?").bind(deviceId).first()
    ]);
    let current = null, baseline = null, currentProjects = [], baselineProjects = [];
    try {
      if (stateRow?.snapshot_json) {
        const doc = JSON.parse(stateRow.snapshot_json);
        current = doc.memory || null;
        currentProjects = Array.isArray(doc.projects) ? doc.projects : [];
      }
      if (deviceRow?.snapshot_json) {
        const doc = JSON.parse(deviceRow.snapshot_json);
        baseline = doc.memory || null;
        baselineProjects = Array.isArray(doc.projects) ? doc.projects : [];
      }
    } catch {
      throw new Error("Stored memory snapshot is invalid; no data was changed.");
    }

    const result = mergeMemorySnapshots(
      current, baseline, body.memory, currentProjects, baselineProjects,
      Array.isArray(body.projects) ? body.projects : []
    );
    const snapshot = JSON.stringify({memory: result.memory, projects: result.projects});
    const stamp = nowSeconds();
    const version = Number(stateRow?.version || 0);
    const writes = await db.batch([
      db.prepare("UPDATE memory_sync_state SET snapshot_json = ?, updated_at = ?, version = version + 1 WHERE id = 1 AND version = ?")
        .bind(snapshot, stamp, version),
      db.prepare(
        "INSERT INTO memory_sync_devices (device_id, snapshot_json, updated_at) " +
        "SELECT ?, ?, ? WHERE changes() = 1 " +
        "ON CONFLICT(device_id) DO UPDATE SET snapshot_json = excluded.snapshot_json, updated_at = excluded.updated_at"
      ).bind(deviceId, snapshot, stamp)
    ]);
    const changedRows = Number(writes?.[0]?.meta?.changes || 0);
    if (changedRows === 1) {
      return {...result, ok: true, device_id: deviceId};
    }
  }
  throw new Error("Memory changed on another device during sync; retry shortly.");
}
