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
  format: document.querySelector("#format"),
  port: document.querySelector("#port"),
  portFooter: document.querySelector("#port-footer"),
  pktFormat: document.querySelector("#pkt-format"),
  pktCount: document.querySelector("#pkt-count"),
  pktError: document.querySelector("#pkt-error"),
  lapCounter: document.querySelector("#lap-counter"),
};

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
    const row = el("div", "tower-row");
    row.style.setProperty("--team-color", info.color);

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

/* ---------- Rafraîchissement ---------- */
async function refresh() {
  try {
    const res = await fetch("/api/state", { cache: "no-store" });
    const state = await res.json();

    const listening = !!state.listening;
    els.live.classList.toggle("is-off", !listening);
    els.liveText.textContent = listening ? "EN DIRECT" : "HORS LIGNE";

    const trackName = (state.track || "MONZA").toUpperCase();
    if (els.track) els.track.textContent = trackName;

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

    const count = (state.positions || []).length;
    if (els.lapCounter) {
      els.lapCounter.textContent = count ? `${count} VOITURE${count > 1 ? "S" : ""} EN PISTE` : "EN ATTENTE";
    }

    renderPositions(state.positions || []);
    renderOvertakes(state.overtakes || []);
    renderNotRunning(state.hors_course || []);
    renderTimeTrial(state.time_trial || []);
  } catch (err) {
    els.live.classList.add("is-off");
    els.liveText.textContent = "ERREUR";
    if (els.status) els.status.textContent = `Erreur de connexion à l’API : ${err}`;
  }
}

refresh();
setInterval(refresh, 500);
