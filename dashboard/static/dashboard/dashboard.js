const statusEl = document.querySelector("#status");
const positionsEl = document.querySelector("#positions");
const overtakesEl = document.querySelector("#overtakes");
const notRunningEl = document.querySelector("#not-running");
const timeTrialEl = document.querySelector("#time-trial");

function empty(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
}

function item(text) {
  const li = document.createElement("li");
  li.textContent = text;
  return li;
}

function renderPositions(positions) {
  empty(positionsEl);
  for (const p of positions) {
    const li = item(`${p.label}`);
    const pos = document.createElement("strong");
    pos.textContent = `P${p.position}`;
    li.prepend(pos, " ");
    positionsEl.appendChild(li);
  }
}

function renderOvertakes(overtakes) {
  empty(overtakesEl);
  for (const o of overtakes) {
    overtakesEl.appendChild(item(o.message));
  }
}

function renderNotRunning(horsCourse) {
  empty(notRunningEl);
  for (const p of horsCourse) {
    notRunningEl.appendChild(item(`${p.status_name} ${p.label}`));
  }
}

function renderTimeTrial(timeTrial) {
  empty(timeTrialEl);
  for (const t of timeTrial) {
    timeTrialEl.appendChild(item(t.message));
  }
}

async function refresh() {
  try {
    const res = await fetch("/api/state", { cache: "no-store" });
    const state = await res.json();
    const listening = state.listening ? "écoute UDP" : "pas d'écoute";
    const error = state.error ? ` | ${state.error}` : "";
    statusEl.textContent = `${listening} | port 20777 | format ${state.packet_format ?? "?"} | paquets ${state.packets_received}${error}`;
    renderPositions(state.positions);
    renderOvertakes(state.overtakes);
    renderNotRunning(state.hors_course);
    renderTimeTrial(state.time_trial);
  } catch (err) {
    statusEl.textContent = `erreur: ${err}`;
  }
}

refresh();
setInterval(refresh, 500);
