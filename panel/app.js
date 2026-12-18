import { CAUSES, FAULTS, STATES, $, clock, diagnosisText, duration, el, number, pill, plain } from "./common.js";
import { createChart } from "./chart.js";
import { DRAWINGS } from "./drawings.js";
import { initHistory, showHistory } from "./history.js";
import { demoSource, liveSource } from "./source.js";

const OFFLINE_AFTER = 10_000;
const PRIORITY = ["critical", "warning", "offline", "learning", "normal"];

let source = null;
let latest = null;
let selected = null; // máquina del detalle
let charts = [];
let alarmKey = "";
let failed = false;
const units = new Map();

export function stateOf(machine, data) {
  if (!machine.lastReading || (!source.demo && data.now - machine.lastReading > OFFLINE_AFTER)) return "offline";
  const open = data.alarms.filter((a) => a.machineId === machine.id && !a.closedAt);
  if (open.some((a) => a.level === "critical")) return "critical";
  if (open.length) return "warning";
  return machine.variables.some((v) => v.mean === null) ? "learning" : "normal";
}

function stateLabel(state, machine, data) {
  if (state !== "learning") return STATES[state];
  return `Aprendiendo ${Math.min(...machine.variables.map((v) => v.learned))}/${data.learning}`;
}

/* Máquinas */

function createUnit(machine) {
  const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  icon.setAttribute("class", "icon");
  icon.setAttribute("viewBox", "0 0 200 110");
  icon.setAttribute("aria-hidden", "true");
  icon.innerHTML = DRAWINGS[machine.kind] ?? "";
  const status = el("span", { className: "unit-state" });
  const gauges = machine.variables.map((v) => {
    const value = el("b");
    const marks = ["ok", "max", "now"].map((name) => el("i", { className: name }));
    const scale = el("span", { className: "scale", ariaHidden: "true" }, ...marks);
    return { value, marks, node: el("span", { className: "gauge" }, el("span", { textContent: v.label }), value, scale) };
  });
  const button = el("button", { type: "button", className: "unit" },
    el("span", { className: "meta", textContent: machine.id }), el("span", { className: "unit-name", textContent: machine.name }),
    status, icon, el("span", { className: "gauges" }, ...gauges.map((g) => g.node)));
  button.addEventListener("click", () => {
    selected = machine.id;
    render(latest);
    if (matchMedia("(max-width: 1180px)").matches) $("detail").scrollIntoView();
  });
  $("line").append(button);
  return { button, status, gauges, shown: "" };
}

function updateUnit(unit, machine, data) {
  const state = stateOf(machine, data);
  const label = stateLabel(state, machine, data);
  unit.button.dataset.state = state;
  unit.button.setAttribute("aria-pressed", String(machine.id === selected));
  if (unit.shown !== label) {
    unit.shown = label;
    unit.status.replaceChildren(pill(state, label));
  }
  machine.variables.forEach((v, i) => {
    const { value, marks: [ok, max, now] } = unit.gauges[i];
    const last = v.values.at(-1);
    value.textContent = last === undefined ? "–" : `${number(last, v.unit)} ${v.unit}`;
    const at = (x) => Math.max(0, Math.min(100, (x / (v.limit * 1.15)) * 100));
    const reach = data.threshold * (v.std ?? 0);
    ok.style.left = `${at((v.mean ?? 0) - reach)}%`;
    ok.style.width = v.mean === null ? "0" : `${at(v.mean + reach) - at(v.mean - reach)}%`;
    max.style.left = `${at(v.limit)}%`;
    now.style.left = `${at(last ?? 0)}%`;
  });
}

/* Detalle */

function buildDetail(machine) {
  $("detail").dataset.machine = machine.id;
  $("detail-title").textContent = machine.name;
  $("feedback").textContent = "";
  charts = machine.variables.map((v) => {
    const value = el("b");
    const chart = createChart(`${v.label} de ${machine.name} en los últimos minutos`);
    const block = el("div", { className: "chart" }, el("div", { className: "reading" }, el("span", { textContent: v.label }), value), chart.svg);
    return { block, value, chart };
  });
  $("charts").replaceChildren(...charts.map((c) => c.block));
  $("faults").hidden = !source.controls;
  $("fault-buttons").replaceChildren(...Object.entries(FAULTS).map(([kind, label]) => {
    const button = el("button", { type: "button", className: "btn btn-small", textContent: label });
    button.setAttribute("aria-label", `Simular falla de ${label.toLowerCase()} en ${machine.name}`);
    button.addEventListener("click", () => startFault(machine, kind));
    return button;
  }));
}

function updateDetail(machine, data) {
  if ($("detail").dataset.machine !== machine.id) buildDetail(machine);
  const state = stateOf(machine, data);
  const label = stateLabel(state, machine, data);
  if ($("detail-state").dataset.shown !== label) {
    $("detail-state").dataset.shown = label;
    $("detail-state").replaceChildren(pill(state, label));
  }
  $("detail-code").textContent = state === "learning"
    ? `${machine.id} · aprendiendo su rango normal`
    : `${machine.id} · últimos ${source.demo ? "300 minutos" : "5 minutos"}`;
  machine.variables.forEach((v, i) => {
    const { value, chart } = charts[i];
    value.replaceChildren(v.values.length ? number(v.values.at(-1), v.unit) : "–", el("small", { textContent: v.unit }));
    chart.update({ times: machine.times, values: v.values, limit: v.limit, unit: v.unit,
      mean: v.mean, reach: data.threshold * (v.std ?? 0) });
  });
  for (const button of $("fault-buttons").children) {
    button.disabled = state !== "normal";
    button.title = state === "normal" ? "" : "Disponible cuando la máquina está en estado normal";
  }
}

async function startFault(machine, kind) {
  try {
    await source.fault(machine.id, kind);
    $("feedback").textContent = `Falla de ${FAULTS[kind].toLowerCase()} iniciada en ${machine.name}. Avanza de a poco: mirá cuánto antes del límite llega el aviso.`;
  } catch {
    $("feedback").textContent = "No se pudo iniciar la falla. Revisá que el simulador esté corriendo.";
  }
}

/* Alarmas */

function alarmSummary(a) {
  if (!a.criticalAt) return a.closedAt ? "Volvió a la normalidad sin llegar al límite." : "Fuera del rango normal, todavía bajo el límite.";
  const lead = (a.criticalAt - a.openedAt) / 1000;
  return lead > 0 ? `Avisó ${duration(lead)} antes de llegar al límite.` : "Llegó al límite sin aviso previo.";
}

export function variableLabel(machineId, variable) {
  const v = latest?.machines.find((m) => m.id === machineId)?.variables.find((x) => x.key === variable);
  return v?.label ?? variable;
}
export const machineName = (id) => latest?.machines.find((m) => m.id === id)?.name ?? id;

function renderAlarms(data) {
  // Se redibuja solo si algo cambió, para no perder el foco del teclado.
  const key = JSON.stringify(data.alarms);
  if (key === alarmKey) return;
  alarmKey = key;
  const items = data.alarms.map((a) => {
    const item = el("li", { className: a.closedAt ? "closed" : "open" },
      el("div", { className: "a-top" }, pill(a.closedAt ? "off" : a.level, STATES[a.level]), el("time", { textContent: clock(a.openedAt) })),
      el("h3", { textContent: `${variableLabel(a.machineId, a.variable)} · ${machineName(a.machineId)}` }),
      el("p", { textContent: alarmSummary(a) }));
    if (a.closedAt) item.append(el("p", { textContent: `Duró ${duration((a.closedAt - a.openedAt) / 1000)}.` }));
    const diagnosis = diagnosisText(a);
    if (diagnosis) item.append(el("p", { className: "diag", textContent: `Diagnóstico: ${diagnosis}` }));
    const actions = el("div", { className: "actions" });
    if (!source.demo && !a.closedAt && !a.acknowledgedAt) actions.append(button("Marcar como vista", () => source.acknowledge(a.id)));
    if (!source.demo && a.closedAt) actions.append(diagnoseButton(a, () => {}));
    if (a.acknowledgedAt && !a.closedAt) item.append(el("p", { textContent: `Vista a las ${clock(a.acknowledgedAt)}.` }));
    if (actions.children.length) item.append(actions);
    return item;
  });
  $("alarms").replaceChildren(...(items.length ? items : [el("li", {}, el("p", { className: "meta", textContent: "Sin alarmas por ahora." }))]));
}

function button(text, action) {
  const node = el("button", { type: "button", className: "btn btn-small", textContent: text });
  node.addEventListener("click", async () => {
    node.disabled = true;
    try {
      await action();
    } catch {
      node.disabled = false;
      node.textContent = "No se pudo. Reintentar";
    }
  });
  return node;
}

/* Diagnóstico */

let diagnosing = null;

export function diagnoseButton(alarm, after) {
  const node = el("button", { type: "button", className: "btn btn-small", textContent: alarm.outcome ? "Editar diagnóstico" : "Diagnosticar" });
  node.addEventListener("click", () => openDiagnosis(alarm, after));
  return node;
}

function openDiagnosis(alarm, after) {
  diagnosing = { alarm, after };
  const form = $("diagnosis-form");
  form.reset();
  $("diagnosis-subject").textContent =
    `${variableLabel(alarm.machineId, alarm.variable)} · ${machineName(alarm.machineId)} · ${clock(alarm.openedAt)}`;
  if (alarm.outcome) form.elements.outcome.value = alarm.outcome;
  form.elements.cause.value = alarm.cause ?? "";
  form.elements.note.value = alarm.note ?? "";
  $("diagnosis-cause").disabled = alarm.outcome !== "real";
  $("diagnosis-error").textContent = "";
  $("diagnosis").showModal();
}

function initDiagnosis() {
  const form = $("diagnosis-form");
  form.addEventListener("change", () => {
    const real = form.elements.outcome.value === "real";
    $("diagnosis-cause").disabled = !real;
    if (!real) form.elements.cause.value = "";
  });
  $("diagnosis-cancel").addEventListener("click", () => $("diagnosis").close());
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const outcome = form.elements.outcome.value;
    if (!outcome) {
      $("diagnosis-error").textContent = "Elegí si fue una falla real o una falsa alarma.";
      return;
    }
    const body = { outcome, cause: form.elements.cause.value || null, note: form.elements.note.value.trim() || null };
    try {
      await source.diagnose(diagnosing.alarm.id, body);
      $("diagnosis").close();
      alarmKey = "";
      diagnosing.after();
    } catch {
      $("diagnosis-error").textContent = "No se pudo guardar. Revisá la conexión y probá de nuevo.";
    }
  });
}

/* Encabezado */

const SUMMARY = {
  critical: (n) => `${n} en estado crítico`, warning: (n) => `${n} con advertencia`, offline: (n) => `${n} sin señal`,
  learning: () => "Aprendiendo el rango normal", normal: () => "Planta en funcionamiento normal",
};

function renderStatus(data) {
  const states = data.machines.map((m) => stateOf(m, data));
  const worst = PRIORITY.find((s) => states.includes(s));
  const count = states.filter((s) => s === worst).length;
  const text = SUMMARY[worst](`${count} ${count === 1 ? "máquina" : "máquinas"}`);
  if ($("plant-state").textContent !== text) $("plant-state").replaceChildren(pill(worst, text));
  const open = data.alarms.filter((a) => !a.closedAt).length;
  $("open-count").textContent = open;
  $("open-label").textContent = open === 1 ? "alarma abierta" : "alarmas abiertas";
  $("clock").textContent = clock(data.now).slice(0, 5);
}

function render(data) {
  latest = data;
  if (failed) {
    failed = false;
    $("notice").hidden = true;
  }
  // Al abrir se muestra la máquina con más problemas; después manda lo que elija la persona.
  selected ??= [...data.machines].sort((a, b) => PRIORITY.indexOf(stateOf(a, data)) - PRIORITY.indexOf(stateOf(b, data)))[0].id;
  for (const machine of data.machines) {
    if (!units.has(machine.id)) units.set(machine.id, createUnit(machine));
    updateUnit(units.get(machine.id), machine, data);
    if (machine.id === selected) updateDetail(machine, data);
  }
  renderAlarms(data);
  renderStatus(data);
}

function showError() {
  failed = true;
  $("notice").textContent = "Se perdió la conexión con el servidor. Se muestran los últimos datos recibidos; se reintenta automáticamente.";
  $("notice").hidden = false;
}

/* Detector */

async function renderDetector() {
  const response = await fetch("evaluation.json");
  if (!response.ok) return;
  const e = await response.json();
  $("evaluation-text").textContent =
    `Medido con ${plain(e.overall.faults)} fallas simuladas en ${e.machineMonths} meses de máquina, con una lectura por minuto. ` +
    `Avisó antes del límite en el ${plain(e.overall.earlyPct)} % de los casos y dio ${plain(e.falsePerMachineMonth)} falsas alarmas ` +
    "por máquina y mes. Son resultados de laboratorio: en una planta real hay que volver a medir.";
  const row = (tag, cells) => el("tr", {}, ...cells.map((c) => el(tag, { textContent: c })));
  const line = (label, s) => [label, plain(s.faults), `${plain(s.earlyPct)} %`, `${plain(s.medianLead)} min`];
  $("evaluation-table").replaceChildren(
    el("thead", {}, row("th", ["Tipo de falla", "Casos", "Avisó antes del límite", "Anticipación mediana"])),
    el("tbody", {}, ...Object.entries(e.byKind).map(([k, s]) => row("td", line(FAULTS[k], s)))),
    el("tfoot", {}, row("td", line("Total", e.overall))));
  const block = [["Método", "Media móvil exponencial"], ["Umbral", `${plain(e.threshold)} desvíos`],
    ["Aprendizaje", "120 lecturas"], ["Datos", "Simulados"]];
  $("title-block").replaceChildren(...block.map(([k, v]) => el("div", {}, el("dt", { textContent: k }), el("dd", { textContent: v }))));
}

/* Navegación */

const VIEWS = ["monitor", "historial", "detector"];

function route() {
  const view = VIEWS.find((v) => location.hash === `#${v}`) ?? (location.hash === "#alarmas" ? "monitor" : "monitor");
  for (const v of VIEWS) $(`view-${v}`).hidden = v !== view;
  for (const link of document.querySelectorAll("nav a")) {
    if (link.dataset.view === view) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
  }
  if (view === "historial") showHistory();
  if (view === "monitor" && latest) render(latest);
}

/* Inicio */

function startPlayer() {
  const { player } = source;
  const seek = $("seek");
  seek.max = player.last;
  seek.value = player.index;
  seek.addEventListener("input", () => player.seek(Number(seek.value)));
  const play = $("play");
  const toggle = (on) => {
    if (on) player.play(); else player.pause();
    play.textContent = on ? "Pausar" : "Reproducir";
  };
  play.addEventListener("click", () => toggle(!player.playing));
  toggle(!matchMedia("(prefers-reduced-motion: reduce)").matches);
  $("player").hidden = false;
}

async function start() {
  initDiagnosis();
  const wantsDemo = new URLSearchParams(location.search).has("demo");
  const response = wantsDemo ? null : await fetch("api/panel").catch(() => null);
  if (response?.ok) {
    source = liveSource(await response.json());
    $("source").textContent = "En vivo · planta simulada";
  } else if (wantsDemo || response?.status === 404) {
    source = demoSource(await (await fetch("demo.json")).json()); // sin servidor, como en GitHub Pages
    $("source").textContent = "Demostración · corrida grabada";
  } else {
    $("plant-state").textContent = "Sin conexión";
    $("notice").textContent = "El servidor no responde. Revisá que los contenedores estén corriendo y recargá la página.";
    $("notice").hidden = false;
    return;
  }
  source.start((data) => {
    render(data);
    if (source.player) $("seek").value = source.player.index;
  }, showError);
  if (source.player) startPlayer();
  initHistory(source, { machines: latest.machines, diagnoseButton });
  addEventListener("hashchange", route);
  addEventListener("resize", () => latest && render(latest));
  route();
  renderDetector().catch(() => {});
}

start();
