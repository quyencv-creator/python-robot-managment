// Read-only debug map (P3-05). Robots colored by liveness first, then activity.
const COLORS = {
  IDLE: "#4c8dff", ASSIGNED: "#9b7bff", BUSY: "#2fb96b", CHARGING: "#f5a524",
  FAULTED: "#e5484d", MAINTENANCE: "#8a90a0", SUSPECT: "#ffb3b3", OFFLINE: "#5a1d1f",
};
const ORDER = ["BUSY", "ASSIGNED", "IDLE", "CHARGING", "FAULTED", "MAINTENANCE", "SUSPECT", "OFFLINE"];
const canvas = document.getElementById("map");
const ctx = canvas.getContext("2d");
let map = null, cell = 5, background = null;

function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

function drawBackground() {
  const off = document.createElement("canvas");
  off.width = canvas.width; off.height = canvas.height;
  const g = off.getContext("2d");
  g.fillStyle = css("--panel"); g.fillRect(0, 0, off.width, off.height);
  g.fillStyle = css("--shelf");
  for (const i of map.blocked) g.fillRect((i % map.width) * cell, Math.floor(i / map.width) * cell, cell, cell);
  g.fillStyle = "#4c8dff55";
  for (const [x, y] of map.stations) g.fillRect(x * cell - cell, y * cell - cell, cell * 3, cell * 3);
  g.fillStyle = "#f5a52466";
  for (const [x, y] of map.chargers) g.fillRect(x * cell - cell, y * cell - cell, cell * 3, cell * 2);
  background = off;
}

function key(liveness, state) { return liveness === "ONLINE" ? state : liveness; }

function draw(snap) {
  if (!background) return;
  ctx.drawImage(background, 0, 0);
  const r = Math.max(2, cell * 0.45);
  for (const [, x, y, , state, liveness] of snap.robots) {
    ctx.fillStyle = COLORS[key(liveness, state)] || "#fff";
    ctx.beginPath(); ctx.arc(x * cell + cell / 2, y * cell + cell / 2, r, 0, 2 * Math.PI); ctx.fill();
  }
  const counts = {};
  for (const [, , , , state, liveness] of snap.robots) { const k = key(liveness, state); counts[k] = (counts[k] || 0) + 1; }
  document.getElementById("counts").innerHTML =
    `<span>robots <b>${snap.robots.length}</b></span>` +
    ORDER.filter(k => counts[k]).map(k => `<span><i class="sw" style="background:${COLORS[k]}"></i>${k} <b>${counts[k]}</b></span>`).join("");
}

function legend() {
  document.getElementById("legend").innerHTML = ORDER.map(k =>
    `<div class="row"><i class="sw" style="background:${COLORS[k]}"></i><b>${k}</b></div>`).join("") +
    `<div class="row" style="margin-top:10px">▢ shelf · <span style="color:#4c8dff">■</span> station · <span style="color:#f5a524">■</span> charger</div>`;
}

function connect() {
  const pill = document.getElementById("conn");
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/snapshot`);
  ws.onopen = () => { pill.textContent = "live"; pill.className = "pill ok"; };
  ws.onmessage = (e) => draw(JSON.parse(e.data));
  ws.onclose = () => { pill.textContent = "reconnecting…"; pill.className = "pill bad"; setTimeout(connect, 1000); };
}

(async () => {
  map = await (await fetch("/api/map")).json();
  cell = Math.max(2, Math.floor(Math.min((window.innerWidth - 230) / map.width, (window.innerHeight - 90) / map.height)));
  canvas.width = map.width * cell; canvas.height = map.height * cell;
  drawBackground(); legend(); connect();
})();
