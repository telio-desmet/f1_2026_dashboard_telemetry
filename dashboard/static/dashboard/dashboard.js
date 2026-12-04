/* F1 2026 — rendu timing tower.
   Lit /api/state (structure inchangée) et rend une UI façon boîtier F1.
   Aucune dépendance, léger pour PC peu puissant. */

const els = {
  status: document.querySelector("#status"),
  positions: document.querySelector("#positions"),
  positionsEmpty: document.querySelector("#positions-empty"),
  overtakes: document.querySelector("#overtakes"),
  overtakesEmpty: document.querySelector("#overtakes-empty"),
  notRunning: document.querySelector("#not-running"),
  notRunningEmpty: document.querySelector("#not-running-empty"),
  timeTrial: document.querySelector("#time-trial"),
  timeTrialEmpty: document.querySelector("#time-trial-empty"),
  live: document.querySelector("#live"),
  liveText: document.querySelector("#live-text"),
  track: document.querySelector("#track"),
  format: document.querySelector("#format"),
  port: document.querySelector("#port"),
  pktFormat: document.querySelector("#pkt-format"),
  pktCount: document.querySelector("#pkt-count"),
  pktError: document.querySelector("#pkt-error"),
  lapCounter: document.querySelector("#lap-counter"),
};

/* ---------- Données équipes / pilotes F1 2026 (repli visuel) ----------
   Le flux UDP F1 n'envoie qu'un teamId ; on mappe ici nom + couleur.
   Inconnu => couleur neutre. Clés = nom de famille (minuscules). */

const TEAMS = {
  // McLaren
  norris: { team: "McLaren", color: "#FF8000" },
  piastri: { team: "McLaren", color: "#FF8000" },
  // Ferrari
  leclerc: { team: "Ferrari", color: "#E8002D" },
  hamilton: { team: "Ferrari", color: "#E8002D" },
  // Red Bull Racing
  verstappen: { team: "Red Bull Racing", color: "#3671C6" },
  hadjar: { team: "Red Bull Racing", color: "#3671C6" },
  // Mercedes
  russell: { team: "Mercedes", color: "#27F4D2" },
  antonelli: { team: "Mercedes", color: "#27F4D2" },
  // Aston Martin
  alonso: { team: "Aston Martin", color: "#229971" },
  stroll: { team: "Aston Martin", color: "#229971" },
  // Alpine
  gasly: { team: "Alpine", color: "#0093CC" },
  colapinto: { team: "Alpine", color: "#0093CC" },
  // Williams
  albon: { team: "Williams", color: "#64C4FF" },
  sainz: { team: "Williams", color: "#64C4FF" },
  // Haas
  bearman: { team: "Haas F1 Team", color: "#B6BABD" },
  ocon: { team: "Haas F1 Team", color: "#B6BABD" },
  // Audi (ex-Sauber)
  hulkenberg: { team: "Audi", color: "#BB0A30" },
  bortoleto: { team: "Audi", color: "#BB0A30" },
  // Racing Bulls
  lawson: { team: "Racing Bulls", color: "#6692FF" },
  lindblad: { team: "Racing Bulls", color: "#6692FF" },
  // Cadillac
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
  return { code, team: p.team || team.team, color: p.team_color || team.color };
}

/* ---------- Helpers DOM ---------- */

function empty(el) { while (el.firstChild) el.removeChild(el.firstChild); }

function setEmpty(feedEl, emptyEl, hasItems) {
  emptyEl.hidden = hasItems;
  feedEl.hidden = !hasItems;
}

function el(tag, cls, text) {
  const node = document.createElement(tag);
  if (cls) node.className = cls;
  if (text != null) node.textContent = text;
  return node;
}

/* ---------- Rendu ---------- */

function renderPositions(positions) {
  empty(els.positions);
  for (const p of positions) {
    const info = driverInfo(p);
    const li = document.createElement("li");

    const row = el("div", "timing__row timing__row--data");
    row.style.setProperty("--team-color", info.color);

    // POS
    const posCls = "pos" + (p.position === 1 ? " pos--1" : p.position === 2 ? " pos--2" : p.position === 3 ? " pos--3" : "");
    const pos = el("span", "c-pos " + posCls, "P" + p.position);

    // barre équipe
    const barCell = el("span", "c-team");
    barCell.appendChild(el("span", "team-bar"));

    // pilote
    const driverCell = el("span", "c-driver driver");
    const code = el("span", "driver__code", info.code);
    const name = el("span", "driver__name", p.name || p.label || "?");
    driverCell.append(code, name);

    // numéro
    const num = el("span", "c-num num", p.number != null ? String(p.number) : "–");

    // équipe
    const teamCell = el("span", "c-team-name team-name", info.team);

    // statut
    const statusCell = el("span", "c-status");
    const status = el("span", "status", "EN PISTE");
    statusCell.appendChild(status);

    row.append(pos, barCell, driverCell, num, teamCell, statusCell);
    li.appendChild(row);
    els.positions.appendChild(li);
  }
  setEmpty(els.positions, els.positionsEmpty, positions.length > 0);
}

function renderOvertakes(overtakes) {
  empty(els.overtakes);
  for (const o of overtakes) {
    const li = el("li", "ovtk");
    const w1 = el("span", "who", o.overtaking_name || o.overtaking_label || "?");
    const arrow = el("span", "arrow", "▸");
    const w2 = el("span", "who", o.overtaken_name || o.overtaken_label || "?");
    const t1 = el("span", "pos-tag", o.overtaking_after_text || "");
    const t2 = el("span", "pos-tag", o.overtaken_after_text || "");
    li.append(w1, t1, arrow, w2, t2);
    els.overtakes.appendChild(li);
  }
  setEmpty(els.overtakes, els.overtakesEmpty, overtakes.length > 0);
}

function renderNotRunning(horsCourse) {
  empty(els.notRunning);
  for (const p of horsCourse) {
    const li = document.createElement("li");
    const label = el("span", "who", p.label || p.name || "?");
    const statusName = (p.status_name || "DNF").toUpperCase();
    const st = el("span", "status status--" + statusName.toLowerCase().replace(/\s+/g, "-"), statusName);
    st.style.marginLeft = "8px";
    li.append(label, st);
    els.notRunning.appendChild(li);
  }
  setEmpty(els.notRunning, els.notRunningEmpty, horsCourse.length > 0);
}

function renderTimeTrial(timeTrial) {
  empty(els.timeTrial);
  for (const t of timeTrial) {
    const text = t.message || `TT ${t.label ?? ""} ${t.driver_label ?? ""} ${t.time ?? "-"}`.trim();
    els.timeTrial.appendChild(el("li", null, text));
  }
  setEmpty(els.timeTrial, els.timeTrialEmpty, timeTrial.length > 0);
}

/* ---------- Rafraîchissement ---------- */

async function refresh() {
  try {
    const res = await fetch("/api/state", { cache: "no-store" });
    const state = await res.json();

    const listening = !!state.listening;
    els.live.classList.toggle("is-off", !listening);
    els.liveText.textContent = listening ? "LIVE" : "HORS-LIGNE";

    els.format.textContent = `F1 ${state.packet_format ?? "2026"}`;
    els.pktFormat.textContent = state.packet_format ?? "?";
    els.pktCount.textContent = state.packets_received ?? 0;
    els.pktError.textContent = state.error ? ` | ${state.error}` : "";
    els.status.innerHTML = "";
    const msg = listening
      ? `écoute UDP · port ${els.port.textContent} · format ${state.packet_format ?? "?"} · paquets ${state.packets_received ?? 0}`
      : `pas d'écoute UDP · port ${els.port.textContent}`;
    els.status.appendChild(document.createTextNode(msg));
    if (state.error) {
      els.status.appendChild(document.createTextNode(" · "));
      els.status.appendChild(el("span", "err", state.error));
    }

    const count = (state.positions || []).length;
    els.lapCounter.textContent = count ? `${count} voitures en piste` : "";

    renderPositions(state.positions || []);
    renderOvertakes(state.overtakes || []);
    renderNotRunning(state.hors_course || []);
    renderTimeTrial(state.time_trial || []);
  } catch (err) {
    els.live.classList.add("is-off");
    els.liveText.textContent = "ERREUR";
    els.status.textContent = `erreur: ${err}`;
  }
}

refresh();
setInterval(refresh, 500);
