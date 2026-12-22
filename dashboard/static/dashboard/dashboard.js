/* F1 2026 — rendu dashboard télémétrie.
   Lit /api/state et rend une interface style broadcast F1.
   Aucune dépendance, léger pour PC peu puissant. */

const els = {
  status: document.querySelector("#status"),
  positions: document.querySelector("#positions"),
  positionsEmpty: document.querySelector("#positions-empty"),
  overtakes: document.querySelector("#overtakes"),
  overtakesEmpty: document.querySelector("#overtakes-empty"),
  overtakesCount: document.querySelector("#overtakes-count"),
  notRunning: document.querySelector("#not-running"),
  notRunningEmpty: document.querySelector("#not-running-empty"),
  notRunningCount: document.querySelector("#not-running-count"),
  timeTrial: document.querySelector("#time-trial"),
  timeTrialEmpty: document.querySelector("#time-trial-empty"),
  live: document.querySelector("#live"),
  liveText: document.querySelector("#live-text"),
  track: document.querySelector("#track"),
  trackSub: document.querySelector("#track-sub"),
  format: document.querySelector("#format"),
  port: document.querySelector("#port"),
  portFooter: document.querySelector("#port-footer"),
  pktFormat: document.querySelector("#pkt-format"),
  pktCount: document.querySelector("#pkt-count"),
  pktError: document.querySelector("#pkt-error"),
  lapCounter: document.querySelector("#lap-counter"),
  minimapCanvas: document.querySelector("#minimap"),
  minimapEmpty: document.querySelector("#minimap-empty"),
  minimapStatus: document.querySelector("#minimap-status"),
  minimapTrackMeta: document.querySelector("#minimap-track-meta"),
  minimapCount: document.querySelector("#minimap-count"),
  minimapLabelsToggle: document.querySelector("#minimap-labels-toggle"),
};

/* ---------- État minimap & survol croisé ---------- */
const mapState = {
  trackPoints: [],
  trackComplete: false,
  trackLength: null,
  trackName: null,
  cars: new Map(),      // car_index -> état affiché (interpolé)
  targetCars: new Map(), // car_index -> dernière cible reçue
  screenPositions: [],   // [{car_index, sx, sy}] pour le hit-test souris
  showLabels: true,
  highlightedCar: null,
  lastTick: 0,
  rafId: null,
};

let lastPacketsCount = 0;
let pollTimer = null;

/* ---------- Données équipes / pilotes F1 2026 (repli visuel) ---------- */
const TEAMS = {
  norris: { team: "McLaren", color: "#FF8000" },
  piastri: { team: "McLaren", color: "#FF8000" },
  leclerc: { team: "Ferrari", color: "#E8002D" },
  hamilton: { team: "Ferrari", color: "#E8002D" },
  verstappen: { team: "Red Bull Racing", color: "#3671C6" },
  hadjar: { team: "Red Bull Racing", color: "#3671C6" },
  russell: { team: "Mercedes", color: "#27F4D2" },
  antonelli: { team: "Mercedes", color: "#27F4D2" },
  alonso: { team: "Aston Martin", color: "#229971" },
  stroll: { team: "Aston Martin", color: "#229971" },
  gasly: { team: "Alpine", color: "#0093CC" },
  colapinto: { team: "Alpine", color: "#0093CC" },
  albon: { team: "Williams", color: "#64C4FF" },
  sainz: { team: "Williams", color: "#64C4FF" },
  bearman: { team: "Haas F1 Team", color: "#B6BABD" },
  ocon: { team: "Haas F1 Team", color: "#B6BABD" },
  hulkenberg: { team: "Audi", color: "#BB0A30" },
  bortoleto: { team: "Audi", color: "#BB0A30" },
  lawson: { team: "Racing Bulls", color: "#6692FF" },
  lindblad: { team: "Racing Bulls", color: "#6692FF" },
  bottas: { team: "Cadillac", color: "#9C9C9C" },
  perez: { team: "Cadillac", color: "#9C9C9C" },
};

const DRIVER_CODE = {
  verstappen: "VER", leclerc: "LEC", gasly: "GAS", piastri: "PIA",
  norris: "NOR", hamilton: "HAM", russell: "RUS", antonelli: "ANT",
  alonso: "ALO", stroll: "STR", albon: "ALB", sainz: "SAI",
  colapinto: "COL", hadjar: "HAD", bearman: "BEA", ocon: "OCO",
  hulkenberg: "HUL", bortoleto: "BOR", lawson: "LAW", lindblad: "LIN",
  bottas: "BOT", perez: "PER",
};

function surname(name) {
  if (!name) return "";
  const parts = String(name).trim().split(/\s+/);
  return parts[parts.length - 1].toLowerCase();
}

function driverInfo(p) {
  const key = surname(p.name || p.label || "");
  const team = TEAMS[key] || { team: p.team || "—", color: "#888888" };
  const code = DRIVER_CODE[key] || key.slice(0, 3).toUpperCase() || "???";
  return { code, team: p.team || team.team, color: p.team_color || team.color, key };
}

function formatName(name) {
  if (!name) return "—";
  const parts = String(name).trim().split(/\s+/);
  if (parts.length === 1) return parts[0];
  const last = parts.pop();
  return parts.join(" ") + " " + last.toUpperCase();
}

/* ---------- Helpers DOM ---------- */
function empty(el) { while (el.firstChild) el.removeChild(el.firstChild); }

function setEmpty(feedEl, emptyEl, hasItems) {
  if (emptyEl) emptyEl.hidden = hasItems;
  if (feedEl) feedEl.hidden = !hasItems;
}

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

function makeStatusPill(text, variant) {
  const pill = el("span", "status-pill" + (variant ? " status-pill--" + variant : ""));
  pill.appendChild(el("span", null, text));
  return pill;
}

/* ---------- Rendu ---------- */
function renderPositions(positions) {
  empty(els.positions);

  for (const p of positions) {
    const info = driverInfo(p);
    const li = document.createElement("li");
    const row = el("div", "tower-row" + (mapState.highlightedCar === p.car_index ? " is-highlighted" : ""));
    row.dataset.carIndex = String(p.car_index);
    row.style.setProperty("--team-color", info.color);
    row.addEventListener("mouseenter", () => setHighlightedCar(p.car_index));
    row.addEventListener("mouseleave", () => {
      if (mapState.highlightedCar === p.car_index) setHighlightedCar(null);
    });

    // POS
    const posCell = el("div", "t-pos");
    const posBadge = el("div", "pos-badge" + (p.position <= 3 ? " pos-badge--" + p.position : ""));
    posBadge.appendChild(el("span", null, String(p.position)));
    posCell.appendChild(posBadge);

    // TEAM swatch + short name
    const teamCell = el("div", "t-team team-swatch");
    teamCell.appendChild(el("span", "team-swatch__bar"));
    teamCell.appendChild(el("span", "team-swatch__name", info.team));

    // DRIVER code
    const codeCell = el("div", "t-driver");
    codeCell.appendChild(el("span", "driver-code", info.code));

    // NAME
    const nameCell = el("div", "t-name");
    nameCell.appendChild(el("span", "driver-name", formatName(p.name || p.label || "—")));

    // NUMBER
    const numCell = el("div", "t-num");
    numCell.appendChild(el("span", "car-num", p.number != null ? String(p.number) : "—"));

    // STATUS
    const statusCell = el("div", "t-status");
    statusCell.appendChild(makeStatusPill("EN PISTE", null));

    row.append(posCell, teamCell, codeCell, nameCell, numCell, statusCell);
    li.appendChild(row);
    els.positions.appendChild(li);
  }

  setEmpty(els.positions, els.positionsEmpty, positions.length > 0);
}

function renderOvertakes(overtakes) {
  empty(els.overtakes);

  for (const o of overtakes) {
    const li = el("li", "feed-item");
    const wrap = el("div", "ovt");
    const main = el("div", "ovt__main");

    main.appendChild(el("span", "ovt__tag", "OVERTAKE"));

    const line = el("div", "ovt__line");
    line.appendChild(el("span", "ovt__driver ovt__driver--passer", o.overtaking_name || o.overtaking_label || "?"));
    line.appendChild(el("span", "ovt__arrow", "►"));
    line.appendChild(el("span", "ovt__driver ovt__driver--passed", o.overtaken_name || o.overtaken_label || "?"));
    main.appendChild(line);

    const meta = el("div", "ovt__meta");
    const before = o.overtaking_before_text || "?";
    const after = o.overtaking_after_text || "?";
    meta.textContent = `${o.overtaking_label || "?"} ${before} → ${after}`;
    main.appendChild(meta);

    const pos = el("div", "ovt__pos");
    pos.appendChild(el("span", null, o.overtaking_after_text || "P?"));

    wrap.append(main, pos);
    li.appendChild(wrap);
    els.overtakes.appendChild(li);
  }

  if (els.overtakesCount) els.overtakesCount.textContent = String(overtakes.length);
  setEmpty(els.overtakes, els.overtakesEmpty, overtakes.length > 0);
}

function renderNotRunning(horsCourse) {
  empty(els.notRunning);

  for (const p of horsCourse) {
    const li = el("li", "feed-item feed-item--out");
    const row = el("div", "out-row");

    const left = el("div");
    left.appendChild(el("span", "out-row__name", p.name || p.label || "?"));
    const statusName = (p.status_name || "DNF").toUpperCase();
    left.appendChild(el("span", "out-row__sub", `#${p.number ?? "?"} · ${p.label || ""}`));
    row.appendChild(left);

    row.appendChild(makeStatusPill(statusName, "out"));
    li.appendChild(row);
    els.notRunning.appendChild(li);
  }

  if (els.notRunningCount) els.notRunningCount.textContent = String(horsCourse.length);
  setEmpty(els.notRunning, els.notRunningEmpty, horsCourse.length > 0);
}

function renderTimeTrial(timeTrial) {
  empty(els.timeTrial);

  for (const t of timeTrial) {
    const li = el("li", "feed-item feed-item--tt");
    const row = el("div", "tt-row");
    const left = el("div");
    left.appendChild(el("span", "tt-row__label", t.label || "TIME TRIAL"));
    left.appendChild(el("span", "tt-row__driver", t.driver_label && t.driver_label !== "-" ? t.driver_label : "—"));
    row.appendChild(left);

    const time = el("span", "tt-row__time" + (t.valid ? "" : " is-empty"), t.time || "—");
    row.appendChild(time);

    li.appendChild(row);
    els.timeTrial.appendChild(li);
  }

  setEmpty(els.timeTrial, els.timeTrialEmpty, timeTrial.length > 0);
}

/* ---------- Minimap Canvas ---------- */
function setHighlightedCar(carIndex) {
  if (mapState.highlightedCar === carIndex) return;
  mapState.highlightedCar = carIndex;
  for (const row of document.querySelectorAll(".tower-row")) {
    const idx = Number(row.dataset.carIndex);
    row.classList.toggle("is-highlighted", carIndex !== null && idx === carIndex);
  }
  drawMinimap();
}

function resizeMinimapCanvas() {
  const canvas = els.minimapCanvas;
  if (!canvas) return null;
  const rect = canvas.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const w = Math.round(rect.width * dpr);
  const h = Math.round(rect.height * dpr);
  if (canvas.width !== w || canvas.height !== h) {
    canvas.width = w;
    canvas.height = h;
  }
  return { width: rect.width, height: rect.height, dpr };
}

function lerpAngle(a, b, t) {
  let diff = ((b - a + Math.PI) % (2 * Math.PI)) - Math.PI;
  if (diff < -Math.PI) diff += 2 * Math.PI;
  return a + diff * t;
}

function computeMapTransform(width, height) {
  let minX = Infinity, maxX = -Infinity, minZ = Infinity, maxZ = -Infinity;

  for (const pt of mapState.trackPoints) {
    const x = pt[0], z = pt[1];
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (z < minZ) minZ = z;
    if (z > maxZ) maxZ = z;
  }

  for (const car of mapState.cars.values()) {
    if (car.x < minX) minX = car.x;
    if (car.x > maxX) maxX = car.x;
    if (car.z < minZ) minZ = car.z;
    if (car.z > maxZ) maxZ = car.z;
  }

  if (!Number.isFinite(minX)) return null;

  const spanX = Math.max(maxX - minX, 60);
  const spanZ = Math.max(maxZ - minZ, 60);
  const pad = mapState.showLabels ? 30 : 22;
  const availW = Math.max(width - pad * 2, 10);
  const availH = Math.max(height - pad * 2, 10);
  const scale = Math.min(availW / spanX, availH / spanZ);
  const cx = (minX + maxX) * 0.5;
  const cz = (minZ + maxZ) * 0.5;

  return {
    toScreen(x, z) {
      return [
        width * 0.5 + (x - cx) * scale,
        height * 0.5 + (z - cz) * scale,
      ];
    },
    scale,
  };
}

function drawTrackPath(ctx, points, closeLoop, transform) {
  ctx.beginPath();
  const [x0, y0] = transform.toScreen(points[0][0], points[0][1]);
  ctx.moveTo(x0, y0);
  for (let i = 1; i < points.length; i++) {
    const [sx, sy] = transform.toScreen(points[i][0], points[i][1]);
    ctx.lineTo(sx, sy);
  }
  if (closeLoop) ctx.closePath();
}

function drawStartFinish(ctx, points, transform) {
  if (points.length < 2) return;
  const [x0, y0] = transform.toScreen(points[0][0], points[0][1]);
  const [x1, y1] = transform.toScreen(points[1][0], points[1][1]);
  const dx = x1 - x0;
  const dy = y1 - y0;
  const len = Math.hypot(dx, dy);
  if (len < 0.01) return;
  const nx = -dy / len;
  const ny = dx / len;
  const half = 9;

  ctx.save();
  ctx.strokeStyle = "#e10600";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(x0 - nx * half, y0 - ny * half);
  ctx.lineTo(x0 + nx * half, y0 + ny * half);
  ctx.stroke();

  ctx.strokeStyle = "#ffffff";
  ctx.lineWidth = 2;
  ctx.setLineDash([3, 3]);
  ctx.beginPath();
  ctx.moveTo(x0 - nx * half, y0 - ny * half);
  ctx.lineTo(x0 + nx * half, y0 + ny * half);
  ctx.stroke();
  ctx.restore();
}

function drawMinimap() {
  const canvas = els.minimapCanvas;
  if (!canvas) return;
  const size = resizeMinimapCanvas();
  if (!size) return;

  const { width, height, dpr } = size;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);

  const hasCars = mapState.cars.size > 0;
  const hasTrack = mapState.trackPoints.length >= 2;
  if (!hasCars && !hasTrack) {
    mapState.screenPositions = [];
    return;
  }

  const transform = computeMapTransform(width, height);
  if (!transform) return;

  // 1) Tracé du circuit
  if (hasTrack) {
    ctx.save();
    ctx.lineJoin = "round";
    ctx.lineCap = "round";

    // Halo discret
    drawTrackPath(ctx, mapState.trackPoints, mapState.trackComplete, transform);
    ctx.strokeStyle = "rgba(56, 189, 248, 0.09)";
    ctx.lineWidth = 18;
    ctx.stroke();

    // Bordure extérieure
    drawTrackPath(ctx, mapState.trackPoints, mapState.trackComplete, transform);
    ctx.strokeStyle = "#343445";
    ctx.lineWidth = 11;
    ctx.stroke();

    // Asphalte
    drawTrackPath(ctx, mapState.trackPoints, mapState.trackComplete, transform);
    ctx.strokeStyle = "#1b1b24";
    ctx.lineWidth = 7.5;
    ctx.stroke();

    // Ligne médiane en pointillés
    drawTrackPath(ctx, mapState.trackPoints, mapState.trackComplete, transform);
    ctx.strokeStyle = "rgba(255, 255, 255, 0.16)";
    ctx.lineWidth = 1;
    ctx.setLineDash([4, 6]);
    ctx.stroke();
    ctx.restore();

    drawStartFinish(ctx, mapState.trackPoints, transform);
  }

  // 2) Voitures triées pour la lisibilité (leaders, joueur et survol au-dessus)
  const cars = Array.from(mapState.cars.values()).sort((a, b) => {
    const score = (c) => {
      if (c.car_index === mapState.highlightedCar) return 1000;
      if (c.isPlayer) return 900;
      if (c.position === 1) return 800;
      if (c.position && c.position <= 3) return 700 - c.position;
      if (c.out) return -100;
      return c.position ? 500 - c.position : 0;
    };
    return score(a) - score(b);
  });

  const screenPos = [];
  ctx.save();
  ctx.font = '800 9px "Titillium Web", "Segoe UI", sans-serif';
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";

  for (const car of cars) {
    const [sx, sy] = transform.toScreen(car.x, car.z);
    screenPos.push({ car_index: car.car_index, sx, sy });

    const isHighlighted = car.car_index === mapState.highlightedCar;
    const isLeader = car.position === 1;
    const isImportant = isHighlighted || isLeader || car.isPlayer;
    const radius = isHighlighted ? 7 : (isLeader || car.isPlayer ? 6 : 4.5);

    // Direction si connue (vitesse prioritaire, sinon yaw)
    let dirX = 0, dirY = 0;
    const speed = Math.hypot(car.vx || 0, car.vz || 0);
    if (speed > 1) {
      dirX = car.vx / speed;
      dirY = car.vz / speed;
    } else if (car.yaw) {
      dirX = Math.sin(car.yaw);
      dirY = Math.cos(car.yaw);
    }

    if (isHighlighted || isLeader) {
      ctx.beginPath();
      ctx.arc(sx, sy, radius + 4, 0, Math.PI * 2);
      ctx.fillStyle = isHighlighted ? "rgba(56, 189, 248, 0.25)" : "rgba(225, 6, 0, 0.25)";
      ctx.fill();
    }

    if (dirX !== 0 || dirY !== 0) {
      ctx.beginPath();
      ctx.moveTo(sx, sy);
      ctx.lineTo(sx + dirX * (radius + 4), sy + dirY * (radius + 4));
      ctx.strokeStyle = car.out ? "rgba(255, 106, 100, 0.5)" : car.color;
      ctx.lineWidth = 2;
      ctx.stroke();
    }

    ctx.globalAlpha = car.out ? 0.45 : 1;
    ctx.beginPath();
    ctx.arc(sx, sy, radius + 1.4, 0, Math.PI * 2);
    ctx.fillStyle = "#0b0b0e";
    ctx.fill();

    ctx.beginPath();
    ctx.arc(sx, sy, radius, 0, Math.PI * 2);
    ctx.fillStyle = car.color;
    ctx.fill();

    if (isImportant) {
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = isHighlighted ? "#38bdf8" : "#ffffff";
      ctx.stroke();
    }
    ctx.globalAlpha = 1;

    if (mapState.showLabels || isImportant) {
      const label = car.code;
      const tw = ctx.measureText(label).width;
      const pw = tw + 6;
      const ph = 12;
      const lx = sx - pw * 0.5;
      const ly = sy - radius - ph - 3;

      ctx.fillStyle = isHighlighted
        ? "rgba(56, 189, 248, 0.92)"
        : isLeader
          ? "rgba(225, 6, 0, 0.9)"
          : "rgba(11, 11, 14, 0.82)";
      ctx.fillRect(lx, ly, pw, ph);

      ctx.fillStyle = isHighlighted ? "#081018" : "#ffffff";
      ctx.fillText(label, sx, ly + ph * 0.5 + 0.5);
    }
  }
  ctx.restore();
  mapState.screenPositions = screenPos;
}

function stepMinimapAnimation(now) {
  const dt = mapState.lastTick ? Math.min((now - mapState.lastTick) / 1000, 0.1) : 0.016;
  mapState.lastTick = now;
  const alpha = 1 - Math.exp(-10 * dt);
  let moving = false;

  for (const [idx, target] of mapState.targetCars.entries()) {
    const cur = mapState.cars.get(idx);
    if (!cur) {
      mapState.cars.set(idx, { ...target });
      moving = true;
      continue;
    }

    const dx = target.x - cur.x;
    const dz = target.z - cur.z;
    const dist = Math.hypot(dx, dz);

    // Saut important (reset / téléportation) -> snap immédiat
    if (dist > 300) {
      cur.x = target.x;
      cur.z = target.z;
    } else if (dist > 0.15) {
      cur.x += dx * alpha;
      cur.z += dz * alpha;
      moving = true;
    } else {
      cur.x = target.x;
      cur.z = target.z;
    }

    cur.vx = target.vx;
    cur.vz = target.vz;
    cur.yaw = lerpAngle(cur.yaw || 0, target.yaw || 0, alpha);
    cur.color = target.color;
    cur.code = target.code;
    cur.position = target.position;
    cur.isPlayer = target.isPlayer;
    cur.out = target.out;
    cur.name = target.name;
    cur.number = target.number;
  }

  for (const idx of Array.from(mapState.cars.keys())) {
    if (!mapState.targetCars.has(idx)) {
      mapState.cars.delete(idx);
      moving = true;
    }
  }

  drawMinimap();

  if (moving) {
    mapState.rafId = requestAnimationFrame(stepMinimapAnimation);
  } else {
    mapState.rafId = null;
  }
}

function updateMinimap(state) {
  const motion = state.motion || [];
  mapState.trackPoints = state.track_points || [];
  mapState.trackComplete = !!state.track_complete;
  mapState.trackLength = state.track_length || null;
  mapState.trackName = state.track || null;

  const seen = new Set();
  for (const c of motion) {
    const info = driverInfo(c);
    seen.add(c.car_index);
    mapState.targetCars.set(c.car_index, {
      car_index: c.car_index,
      x: c.x,
      z: c.z,
      vx: c.vx || 0,
      vz: c.vz || 0,
      yaw: c.yaw || 0,
      color: info.color,
      code: info.code,
      position: c.position,
      isPlayer: !!c.is_player,
      out: !!c.out,
      name: c.name,
      number: c.number,
    });
  }
  for (const idx of Array.from(mapState.targetCars.keys())) {
    if (!seen.has(idx)) mapState.targetCars.delete(idx);
  }

  const hasData = motion.length > 0 || mapState.trackPoints.length >= 2;
  if (els.minimapEmpty) els.minimapEmpty.hidden = hasData;

  if (els.minimapStatus) {
    els.minimapStatus.textContent = !hasData
      ? "EN ATTENTE"
      : mapState.trackComplete
        ? "TRACÉ OK"
        : "TRACÉ AUTO";
  }

  if (els.minimapTrackMeta) {
    const parts = [];
    if (mapState.trackName) parts.push(mapState.trackName.toUpperCase());
    if (mapState.trackLength) parts.push(`${mapState.trackLength.toLocaleString("fr-FR")} M`);
    else if (mapState.trackPoints.length >= 2) parts.push(`${mapState.trackPoints.length} PTS`);
    els.minimapTrackMeta.textContent = parts.length ? parts.join(" · ") : "CIRCUIT —";
  }

  if (els.minimapCount) {
    const n = motion.length;
    els.minimapCount.textContent = `${n} VOITURE${n > 1 ? "S" : ""}`;
  }

  if (mapState.rafId === null) {
    mapState.lastTick = 0;
    mapState.rafId = requestAnimationFrame(stepMinimapAnimation);
  }
}

/* ---------- Interactions minimap ---------- */
if (els.minimapLabelsToggle) {
  els.minimapLabelsToggle.addEventListener("click", () => {
    mapState.showLabels = !mapState.showLabels;
    els.minimapLabelsToggle.classList.toggle("is-active", mapState.showLabels);
    els.minimapLabelsToggle.setAttribute("aria-pressed", String(mapState.showLabels));
    drawMinimap();
  });
}

if (els.minimapCanvas) {
  els.minimapCanvas.addEventListener("mousemove", (evt) => {
    const rect = els.minimapCanvas.getBoundingClientRect();
    const mx = evt.clientX - rect.left;
    const my = evt.clientY - rect.top;
    let best = null;
    let bestDist = 14;
    for (const item of mapState.screenPositions) {
      const d = Math.hypot(item.sx - mx, item.sy - my);
      if (d < bestDist) {
        bestDist = d;
        best = item.car_index;
      }
    }
    els.minimapCanvas.style.cursor = best !== null ? "pointer" : "default";
    setHighlightedCar(best);
  });
  els.minimapCanvas.addEventListener("mouseleave", () => {
    els.minimapCanvas.style.cursor = "default";
    setHighlightedCar(null);
  });
}

if (typeof ResizeObserver !== "undefined" && els.minimapCanvas) {
  new ResizeObserver(() => drawMinimap()).observe(els.minimapCanvas);
} else {
  window.addEventListener("resize", () => drawMinimap());
}

/* ---------- Rafraîchissement ---------- */
async function refresh() {
  let nextDelay = 500;
  try {
    const res = await fetch("/api/state", { cache: "no-store" });
    const state = await res.json();

    const listening = !!state.listening;
    els.live.classList.toggle("is-off", !listening);
    els.liveText.textContent = listening ? "EN DIRECT" : "HORS LIGNE";

    const trackName = (state.track || "MONZA").toUpperCase();
    if (els.track) els.track.textContent = trackName;
    if (els.trackSub && state.track_long_name) {
      els.trackSub.textContent = state.track_long_name.toUpperCase();
    }

    const fmt = `F1 ${state.packet_format ?? "2026"}`;
    if (els.format) els.format.textContent = fmt;
    if (els.pktFormat) els.pktFormat.textContent = state.packet_format ?? "?";
    if (els.pktCount) els.pktCount.textContent = state.packets_received ?? 0;
    if (els.portFooter && els.port) els.portFooter.textContent = els.port.textContent;

    if (els.pktError) els.pktError.textContent = state.error ? ` · ${state.error}` : "";

    if (els.status) {
      empty(els.status);
      const msg = listening
        ? `Réception UDP active sur le port ${els.port ? els.port.textContent : "20777"} · format ${state.packet_format ?? "?"} · ${state.packets_received ?? 0} paquets`
        : `En attente de flux UDP sur le port ${els.port ? els.port.textContent : "20777"}`;
      els.status.appendChild(document.createTextNode(msg));
      if (state.error) {
        els.status.appendChild(document.createTextNode(" · "));
        els.status.appendChild(el("span", "err", state.error));
      }
    }

    const positions = state.positions || [];
    const count = positions.length;
    const leaderLap = positions.length ? positions[0].lap : null;
    if (els.lapCounter) {
      if (leaderLap && state.total_laps) {
        els.lapCounter.textContent = `TOUR ${leaderLap} / ${state.total_laps} · ${count} VOIT.`;
      } else if (leaderLap) {
        els.lapCounter.textContent = `TOUR ${leaderLap} · ${count} VOITURE${count > 1 ? "S" : ""}`;
      } else {
        els.lapCounter.textContent = count ? `${count} VOITURE${count > 1 ? "S" : ""} EN PISTE` : "EN ATTENTE";
      }
    }

    renderPositions(positions);
    renderOvertakes(state.overtakes || []);
    renderNotRunning(state.hors_course || []);
    renderTimeTrial(state.time_trial || []);
    updateMinimap(state);

    const pktCount = state.packets_received ?? 0;
    if (listening && pktCount !== lastPacketsCount) {
      nextDelay = 120;
    } else if (listening && (state.motion || []).length > 0) {
      nextDelay = 180;
    }
    lastPacketsCount = pktCount;
  } catch (err) {
    els.live.classList.add("is-off");
    els.liveText.textContent = "ERREUR";
    if (els.status) els.status.textContent = `Erreur de connexion à l’API : ${err}`;
  } finally {
    if (pollTimer !== null) clearTimeout(pollTimer);
    pollTimer = setTimeout(refresh, nextDelay);
  }
}

refresh();
