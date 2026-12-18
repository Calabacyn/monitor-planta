import { STATES, $, diagnosisText, duration, el, percent, plain, stamp } from "./common.js";
import { createChart } from "./chart.js";

let source = null;
let options = null;
let range = null;
let machine = null; // máquina de la tendencia
let offset = 0;
let loadedAt = 0;
let charts = [];

const ratio = (a, b) => (b ? a / b : null);
const names = () => Object.fromEntries(options.machines.map((m) => [m.id, m.name]));
const labels = () => Object.fromEntries(options.machines[0].variables.map((v) => [v.key, v.label]));

export function initHistory(src, opts) {
  source = src;
  options = opts;
  range = source.ranges[0];
  machine = options.machines[0].id;
  $("ranges").replaceChildren(...source.ranges.map((r) => {
    const button = el("button", { type: "button", textContent: r.label });
    button.addEventListener("click", () => { range = r; load(); });
    button.dataset.key = r.key;
    return button;
  }));
  $("filter-machine").append(...options.machines.map((m) => el("option", { value: m.id, textContent: m.name })));
  for (const id of ["filter-machine", "filter-diagnosis"]) $(id).addEventListener("change", () => loadLog());
  $("log-more").addEventListener("click", () => loadLog(true));
  $("history-note").textContent = source.demo
    ? "Corrida simulada de 25 horas. Los diagnósticos salen de la simulación."
    : "Indicadores calculados con el resumen por minuto.";
}

export function showHistory() {
  if (Date.now() - loadedAt > 30_000) load();
}

async function load() {
  loadedAt = Date.now();
  for (const b of $("ranges").children) b.setAttribute("aria-pressed", String(b.dataset.key === range.key));
  setLink($("export-alarms"), source.alarmsCsv(range));
  try {
    const summary = await source.summary(range);
    renderKpis(summary.plant);
    renderMachines(summary);
    await Promise.all([loadTrend(), loadLog()]);
  } catch {
    $("kpis").replaceChildren(el("div", {}, el("dt", { textContent: "No se pudo cargar el historial." }),
      el("dd", { textContent: "–" })));
  }
}

function setLink(link, url) {
  link.hidden = !url;
  if (url) link.href = url;
}

function renderKpis(p) {
  const tiles = [
    ["Disponibilidad", percent(p.availability), "tiempo sin falla"],
    ["Fallas", plain(p.failures), `${plain(p.alarms)} alarmas en total`],
    ["MTBF", duration(p.mtbf), "tiempo medio entre fallas"],
    ["MTTR", duration(p.mttr), "tiempo medio de recuperación"],
    ["Aviso anticipado", percent(ratio(p.early, p.failures), 0), `${plain(p.early)} de ${plain(p.failures)} fallas`],
    ["Precisión confirmada", percent(p.precision, 0),
      `${plain(p.real + p.false)} diagnosticadas · ${plain(p.pending)} pendientes`],
  ];
  $("kpis").replaceChildren(...tiles.map(([label, value, note]) =>
    el("div", {}, el("dt", { textContent: label }), el("dd", {}, value, el("small", { textContent: note })))));
}

function row(cells, tag = "td") {
  return el("tr", {}, ...cells.map((c) => (c instanceof Node ? el(tag, {}, c) : el(tag, { textContent: c }))));
}

function machineCells(m) {
  return [percent(m.availability), plain(m.failures), duration(m.mtbf), duration(m.mttr),
    percent(ratio(m.early, m.failures), 0), duration(m.medianLead),
    m.real + m.false + m.pending ? `${m.real} R · ${m.false} F · ${m.pending} P` : "–"];
}

function renderMachines(summary) {
  const head = row(["Máquina", "Disponib.", "Fallas", "MTBF", "MTTR", "Aviso antic.", "Antic. mediana", "Diagnóstico"], "th");
  const rows = summary.machines.map((m) => {
    const tr = row([m.name, ...machineCells(m)]);
    tr.className = "selectable";
    tr.tabIndex = 0;
    tr.setAttribute("aria-selected", String(m.id === machine));
    const pick = () => { machine = m.id; renderMachines(summary); loadTrend(); };
    tr.addEventListener("click", pick);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    return tr;
  });
  $("machine-table").replaceChildren(el("thead", {}, head), el("tbody", {}, ...rows),
    el("tfoot", {}, row(["Planta", ...machineCells(summary.plant)])));
}

async function loadTrend() {
  const data = await source.series(machine, range);
  $("trend-title").textContent = names()[machine];
  const hours = data.bucket >= 3600;
  $("trend-meta").textContent = `Tendencia · un punto cada ${hours ? `${data.bucket / 3600} h` : `${data.bucket / 60} min`}`;
  setLink($("export-readings"), source.readingsCsv(machine, range));
  if (charts.length !== data.variables.length || $("trend").dataset.machine !== machine) {
    $("trend").dataset.machine = machine;
    charts = data.variables.map((v) => {
      const chart = createChart(`${v.label}: promedio, mínimo y máximo en el período`);
      const value = el("b");
      const block = el("div", { className: "chart" },
        el("div", { className: "reading" }, el("span", { textContent: `${v.label} · máx.` }), value), chart.svg);
      return { chart, value, block };
    });
    $("trend").replaceChildren(...charts.map((c) => c.block));
  }
  data.variables.forEach((v, i) => {
    const { chart, value } = charts[i];
    const max = v.max.length ? Math.max(...v.max) : null;
    value.replaceChildren(max === null ? "–" : max.toLocaleString("es-AR", { maximumFractionDigits: 2 }),
      el("small", { textContent: max === null ? "" : v.unit }));
    chart.update({ times: data.times, values: v.avg, low: v.min, high: v.max, limit: v.limit, unit: v.unit,
      spans: data.failures, start: data.start, end: data.end, long: true, mean: null, reach: 0 });
  });
  if (!data.times.length) $("trend-meta").textContent = "Sin lecturas en este período";
}

async function loadLog(more = false) {
  offset = more ? offset + 50 : 0;
  const filters = { machine: $("filter-machine").value, diagnosis: $("filter-diagnosis").value, offset };
  const { items, total } = await source.alarms(range, filters);
  const variable = labels();
  const machinesById = names();
  const rows = items.map((a) => {
    const lead = a.criticalAt ? (a.criticalAt - a.openedAt) / 1000 : null;
    const level = el("span", { className: "tag", textContent: STATES[a.level] });
    level.dataset.level = a.level;
    const action = source.demo || !a.closedAt ? "" : options.diagnoseButton(a, () => { loadedAt = 0; load(); });
    const what = el("span", {}, `${variable[a.variable]} `, el("span", { className: "meta", textContent: machinesById[a.machineId] }));
    return row([stamp(a.openedAt), what, level,
      lead === null ? "No llegó" : lead > 0 ? duration(lead) : "Sin aviso",
      a.closedAt ? duration((a.closedAt - a.openedAt) / 1000) : "En curso",
      diagnosisText(a) ?? (a.closedAt ? "Pendiente" : "–"), action]);
  });
  const body = $("log").querySelector("tbody");
  if (more && body) body.append(...rows);
  else {
    $("log").replaceChildren(el("thead", {}, row(["Inicio", "Alarma", "Nivel", "Avisó antes", "Duración", "Diagnóstico", ""], "th")),
      el("tbody", {}, ...(rows.length ? rows : [row(["Sin alarmas con estos filtros.", "", "", "", "", "", ""])])));
  }
  const shown = Math.min(offset + items.length, total);
  $("log-count").textContent = total ? `Mostrando ${plain(shown)} de ${plain(total)}` : "";
  $("log-more").hidden = shown >= total;
}
