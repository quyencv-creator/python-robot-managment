// Operator console (P6-01, ARCHITECTURE §7.7). Vanilla JS + canvas. The UI only *reads* robot state and sends
// *intents* (commands) to the API; it never sets a robot's position (D-12).
"use strict";

const COLORS = {
  IDLE: "#4c8dff", ASSIGNED: "#9b7bff", BUSY: "#2fb96b", CHARGING: "#f5a524",
  FAULTED: "#e5484d", MAINTENANCE: "#8a90a0", SUSPECT: "#ff9b9b", OFFLINE: "#6b2427",
};
const ORDER = ["BUSY", "ASSIGNED", "IDLE", "CHARGING", "FAULTED", "MAINTENANCE", "SUSPECT", "OFFLINE"];
const F = { id: 0, x: 1, y: 2, battery: 3, state: 4, live: 5, task: 6, epoch: 7, stuck: 8, goal: 9, age: 10 };

const canvas = document.getElementById("map");
const ctx = canvas.getContext("2d");
const panel = document.getElementById("panel");
const hint = document.getElementById("hint");

let map = null, bg = null, snap = { robots: [], counts: {} };
let view = { scale: 5, ox: 0, oy: 0 };          // screen = world * scale + offset (world unit = 1 cell)
let selected = null, detail = null, picking = null; // picking: "goto" while choosing a target cell
const hidden = new Set(JSON.parse(localStorage.getItem("fleet.hidden") || "[]"));
let dirty = true, frames = 0, lastFps = performance.now();

// ---------- auth: Bearer token kept in localStorage; asked for on the first 401 (P6-03) ----------
let token = localStorage.getItem("fleet.token") || "";
async function api(url, opts = {}) {
  const go = () => fetch(url, { ...opts, headers: { ...(opts.headers || {}), ...(token ? { authorization: `Bearer ${token}` } : {}) } });
  let r = await go();
  if (r.status === 401) {
    token = prompt("API token (FLEET_API_TOKENS):") || "";
    localStorage.setItem("fleet.token", token);
    r = await go();
  }
  return r;
}

const key = (r) => (r[F.live] === "ONLINE" ? r[F.state] : r[F.live]);
const css = (n) => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const esc = (s) => String(s ?? "—").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

// ---------- background (shelves, stations, chargers) rendered once at 1 px per cell, scaled on draw ----------
function buildBackground() {
  bg = document.createElement("canvas");
  bg.width = map.width; bg.height = map.height;
  const g = bg.getContext("2d");
  g.fillStyle = css("--panel"); g.fillRect(0, 0, map.width, map.height);
  g.fillStyle = css("--shelf");
  for (const i of map.blocked) g.fillRect(i % map.width, Math.floor(i / map.width), 1, 1);
  g.fillStyle = "#4c8dff88"; for (const [x, y] of map.stations) g.fillRect(x, y, 1, 1);
  g.fillStyle = "#f5a524aa"; for (const [x, y] of map.chargers) g.fillRect(x, y, 1, 1);
}

function fit() {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  view.scale = Math.max(1, Math.min(w / map.width, h / map.height));
  view.ox = (w - map.width * view.scale) / 2; view.oy = (h - map.height * view.scale) / 2;
  dirty = true;
}

function resize() {
  const dpr = window.devicePixelRatio || 1;
  canvas.width = canvas.clientWidth * dpr; canvas.height = canvas.clientHeight * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  dirty = true;
}

// ---------- drawing: only when something changed (snapshot, pan/zoom, selection) ----------
function draw() {
  if (!map) return;
  const s = view.scale;
  ctx.fillStyle = css("--bg"); ctx.fillRect(0, 0, canvas.clientWidth, canvas.clientHeight);
  ctx.imageSmoothingEnabled = false;
  ctx.drawImage(bg, view.ox, view.oy, map.width * s, map.height * s);

  if (detail && detail.path && detail.robot_id === selected) {      // planned route of the selected robot
    ctx.strokeStyle = "#4c8dffcc"; ctx.lineWidth = Math.max(1.5, s * 0.25); ctx.beginPath();
    detail.path.forEach(([x, y], i) => {
      const px = view.ox + (x + 0.5) * s, py = view.oy + (y + 0.5) * s;
      i ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
    });
    ctx.stroke();
  }

  const r = Math.max(1.5, s * 0.42);
  const byColor = {};                                                // batch by color: one path per state
  for (const row of snap.robots) {
    const k = key(row);
    if (hidden.has(k)) continue;
    (byColor[k] ||= []).push(row);
  }
  for (const [k, rows] of Object.entries(byColor)) {
    ctx.fillStyle = COLORS[k]; ctx.beginPath();
    for (const row of rows) {
      const px = view.ox + (row[F.x] + 0.5) * s, py = view.oy + (row[F.y] + 0.5) * s;
      ctx.moveTo(px + r, py); ctx.arc(px, py, r, 0, 2 * Math.PI);
    }
    ctx.fill();
  }
  const sel = snap.robots.find((row) => row[F.id] === selected);
  if (sel) {
    const px = view.ox + (sel[F.x] + 0.5) * s, py = view.oy + (sel[F.y] + 0.5) * s;
    ctx.strokeStyle = css("--fg"); ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(px, py, r + 4, 0, 2 * Math.PI); ctx.stroke();
  }
  frames++;
}

function loop() {
  if (dirty) { draw(); dirty = false; }
  const now = performance.now();
  if (now - lastFps > 1000) {
    document.getElementById("fps").textContent = `${snap.robots.length} robots · ${frames} draws/s`;
    frames = 0; lastFps = now;
  }
  requestAnimationFrame(loop);
}

// ---------- interaction: pan (drag), zoom (wheel), select (click), pick target (goto) ----------
const toCell = (e) => {
  const b = canvas.getBoundingClientRect();
  return [Math.floor((e.clientX - b.left - view.ox) / view.scale), Math.floor((e.clientY - b.top - view.oy) / view.scale)];
};
let drag = null;
canvas.addEventListener("mousedown", (e) => { drag = { x: e.clientX, y: e.clientY, ox: view.ox, oy: view.oy, moved: false }; });
window.addEventListener("mousemove", (e) => {
  if (!drag) return;
  const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
  if (Math.abs(dx) + Math.abs(dy) > 3) { drag.moved = true; canvas.classList.add("dragging"); }
  view.ox = drag.ox + dx; view.oy = drag.oy + dy; dirty = true;
});
window.addEventListener("mouseup", (e) => {
  const d = drag; drag = null; canvas.classList.remove("dragging");
  if (!d || d.moved || e.target !== canvas) return;
  const [cx, cy] = toCell(e);
  if (picking === "goto") return sendCommand("goto", [cx, cy]).then(stopPicking);
  let best = null, bestD = 2.5;                                      // nearest visible robot within 2.5 cells
  for (const row of snap.robots) {
    if (hidden.has(key(row))) continue;
    const dd = Math.hypot(row[F.x] - cx, row[F.y] - cy);
    if (dd < bestD) { best = row; bestD = dd; }
  }
  select(best ? best[F.id] : null);
});
canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const b = canvas.getBoundingClientRect(), mx = e.clientX - b.left, my = e.clientY - b.top;
  const f = Math.exp(-e.deltaY * 0.0015), ns = Math.min(60, Math.max(1, view.scale * f));
  view.ox = mx - ((mx - view.ox) * ns) / view.scale; view.oy = my - ((my - view.oy) * ns) / view.scale;
  view.scale = ns; dirty = true;
}, { passive: false });
window.addEventListener("keydown", (e) => {
  if (e.key === "Escape") stopPicking();
  if (e.key.toLowerCase() === "f" && document.activeElement.tagName !== "INPUT") fit();
});
document.getElementById("fit").onclick = fit;
document.getElementById("search").addEventListener("change", (e) => {
  const q = e.target.value.trim();
  const row = snap.robots.find((r) => r[F.id] === q || r[F.id].endsWith(q));
  if (row) { select(row[F.id]); center(row); }
});
function center(row) {
  view.ox = canvas.clientWidth / 2 - (row[F.x] + 0.5) * view.scale;
  view.oy = canvas.clientHeight / 2 - (row[F.y] + 0.5) * view.scale; dirty = true;
}
function stopPicking() { picking = null; hint.hidden = true; canvas.classList.remove("picking"); }

function buildFilters() {
  const el = document.getElementById("filters");
  el.innerHTML = ORDER.map((k) =>
    `<label class="${hidden.has(k) ? "off" : ""}" data-k="${k}"><i class="sw" style="background:${COLORS[k]}"></i>${k} <b data-c="${k}">0</b></label>`).join("");
  el.querySelectorAll("label").forEach((lab) => lab.addEventListener("click", () => {
    const k = lab.dataset.k;
    hidden.has(k) ? hidden.delete(k) : hidden.add(k);
    lab.classList.toggle("off"); localStorage.setItem("fleet.hidden", JSON.stringify([...hidden])); dirty = true;
  }));
}
function updateCounts() {
  const c = {};
  for (const row of snap.robots) { const k = key(row); c[k] = (c[k] || 0) + 1; }
  for (const k of ORDER) { const b = document.querySelector(`[data-c="${k}"]`); if (b) b.textContent = c[k] || 0; }
  document.getElementById("degraded").hidden = !snap.degraded;
}

// ---------- robot detail + commands ----------
async function select(id) {
  selected = id; detail = null; stopPicking(); dirty = true;
  if (!id) { panel.innerHTML = '<p class="muted">Click a robot on the map (or search by id).</p>'; return; }
  await refreshDetail();
}
async function refreshDetail() {
  if (!selected) return;
  const r = await api(`/api/robots/${encodeURIComponent(selected)}`);
  if (!r.ok) { panel.innerHTML = `<p class="msg err">Robot ${esc(selected)} not found.</p>`; return; }
  detail = await r.json(); dirty = true; renderDetail();
}
function renderDetail() {
  const d = detail, k = d.liveness === "ONLINE" ? d.state : d.liveness, off = d.liveness === "OFFLINE";
  const idle = d.state === "IDLE" && !off, busy = d.state === "BUSY" || d.state === "ASSIGNED";
  const fl = d.flags || {};
  const bat = Math.round(d.battery), batColor = bat < 20 ? "var(--bad)" : bat < 40 ? "var(--warn)" : "var(--ok)";
  const msg = panel.querySelector(".msg")?.outerHTML || '<div class="msg"></div>';
  panel.innerHTML = `
    <h2><i class="sw" style="background:${COLORS[k]}"></i> ${esc(d.robot_id)}</h2>
    <div class="grid">
      <span>status</span><b>${esc(k)}${d.stuck ? " · stuck" : ""}${fl.paused ? " · paused" : ""}${fl.maintenance ? " · held" : ""}</b>
      <span>position</span><b>(${d.x}, ${d.y})${d.goal ? ` → (${d.goal[0]}, ${d.goal[1]})` : ""}</b>
      <span>battery</span><div>${bat}%<div class="bar"><i style="width:${bat}%;background:${batColor}"></i></div></div>
      <span>task</span><b>${esc(d.task_id)}${d.task ? ` <span class="muted">${esc(d.task.status)} · try ${d.task.attempt}</span>` : ""}</b>
      <span>epoch</span><b>${d.epoch}</b>
      <span>last seen</span><b>${d.seen_s_ago ?? "—"} s ago</b>
      ${d.path ? `<span>route</span><b>${d.path.length - 1} cells</b>` : ""}
    </div>
    <h3>Commands</h3>
    <div class="btns">
      <button data-cmd="goto" ${idle ? "" : "disabled"} title="Pick a cell on the map">Go to…</button>
      <button data-cmd="charge" ${idle ? "" : "disabled"}>Charge</button>
      ${fl.paused ? `<button data-cmd="resume" ${off ? "disabled" : ""}>Resume</button>`
                  : `<button data-cmd="pause" ${off ? "disabled" : ""}>Pause</button>`}
      <button data-cmd="maintenance" ${off || busy ? "disabled" : ""}>Maintenance</button>
      <button data-cmd="return_to_service" ${!off && (fl.maintenance || ["FAULTED", "MAINTENANCE"].includes(d.state)) ? "" : "disabled"}>Return to service</button>
      ${d.task_id ? `<button class="danger" data-cancel="${esc(d.task_id)}">Cancel task</button>` : ""}
    </div>
    ${msg}
    <h3>History</h3>
    <ul class="events">${(d.events || []).map((e) =>
      `<li><time>${new Date(e.ts).toLocaleTimeString()}</time><span>${esc(e.kind)}${e.task_id ? ` · ${esc(e.task_id)}` : ""}${e.actor && e.actor !== "system" ? ` · by ${esc(e.actor)}` : ""}</span></li>`).join("") || '<li class="muted">no events</li>'}</ul>`;
  panel.querySelectorAll("[data-cmd]").forEach((b) => (b.onclick = () => {
    if (b.dataset.cmd === "goto") { picking = "goto"; hint.hidden = false; canvas.classList.add("picking"); return; }
    sendCommand(b.dataset.cmd);
  }));
  const c = panel.querySelector("[data-cancel]");
  if (c) c.onclick = async () => {
    if (!confirm(`Cancel task ${c.dataset.cancel}?`)) return;
    const r = await api(`/api/tasks/${encodeURIComponent(c.dataset.cancel)}/cancel`, { method: "POST" });
    flash(r.ok ? "Task cancelled; robot will be told to abort." : (await r.json()).detail, r.ok);
    refreshDetail();
  };
}
async function sendCommand(kind, target) {
  const body = { kind, ...(target ? { target } : {}) };
  const r = await api(`/api/robots/${encodeURIComponent(selected)}/commands`, {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body),
  });
  const j = await r.json();
  if (!r.ok) return flash(typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail), false);
  flash(`${kind} queued (#${j.command_id})…`, true);
  for (let i = 0; i < 20; i++) {                                     // follow the command until the robot answers
    await new Promise((res) => setTimeout(res, 500));
    const c = await (await api(`/api/commands/${j.command_id}`)).json();
    if (!["PENDING", "SENT"].includes(c.status)) {
      flash(`${kind}: ${c.status}${c.reason ? ` (${c.reason})` : ""}`, ["ACKED", "APPLIED"].includes(c.status));
      break;
    }
  }
  refreshDetail();
}
function flash(text, ok) { const m = panel.querySelector(".msg"); if (m) { m.textContent = text; m.className = `msg ${ok ? "ok" : "err"}`; } }

// ---------- KPIs ----------
async function refreshKpis() {
  try {
    const k = await (await api("/api/kpis?window_s=300")).json();
    const item = (v, l) => `<div class="kpi"><b>${v ?? "—"}</b><span>${l}</span></div>`;
    document.getElementById("kpis").innerHTML =
      item(k.robots, "robots") + item(`${Math.round(k.utilization * 100)}%`, "utilization") +
      item(k.throughput_per_min, "tasks/min (5 min)") + item(k.avg_e2e_s != null ? `${k.avg_e2e_s}s` : null, "avg task time") +
      item(k.p95_wait_s != null ? `${k.p95_wait_s}s` : null, "p95 queue wait") + item(k.queue, "queued") +
      item(k.reassignments, "reassigned (5 min)") + item(k.offline_detections, "offline (5 min)") + item(k.failed, "failed (5 min)");
  } catch { /* API restarting; next tick */ }
}

// ---------- live data ----------
function connect() {
  const pill = document.getElementById("conn");
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/snapshot${token ? `?token=${encodeURIComponent(token)}` : ""}`);
  ws.onopen = () => { pill.textContent = "live"; pill.className = "pill ok"; };
  ws.onmessage = (e) => { snap = JSON.parse(e.data); updateCounts(); dirty = true; };
  ws.onclose = () => { pill.textContent = "reconnecting…"; pill.className = "pill bad"; setTimeout(connect, 1000); };
}

(async () => {
  map = await (await api("/api/map")).json();
  buildBackground(); buildFilters(); resize(); fit(); connect(); refreshKpis();
  setInterval(refreshKpis, 3000);
  setInterval(() => { if (selected && !picking) refreshDetail(); }, 2000);
  window.addEventListener("resize", () => { resize(); dirty = true; });
  requestAnimationFrame(loop);
})();
