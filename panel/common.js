export const $ = (id) => document.getElementById(id);

export function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children.filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export const STATES = {
  normal: "Normal",
  learning: "Aprendiendo",
  warning: "Advertencia",
  critical: "Crítica",
  offline: "Sin señal",
};
export const FAULTS = { bearing: "Rodamiento", cooling: "Refrigeración", jam: "Atasco" };
export const CAUSES = { bearing: "Rodamiento", cooling: "Refrigeración", jam: "Atasco o sobrecarga", other: "Otra" };

/** Indicador de estado: punto de color y texto (el color nunca va solo). */
export function pill(state, text = STATES[state]) {
  const node = el("span", { className: "pill" }, el("i", { ariaHidden: "true" }), text);
  node.dataset.state = state;
  return node;
}

const locale = "es-AR";
export const number = (value, unit) => {
  const digits = unit === "mm/s" ? 2 : 1;
  return value.toLocaleString(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits });
};
export const plain = (value) => value.toLocaleString(locale);
export const percent = (ratio, digits = 1) =>
  ratio === null || ratio === undefined ? "–" : `${(ratio * 100).toLocaleString(locale, { maximumFractionDigits: digits })} %`;
export const clock = (ms) => new Date(ms).toLocaleTimeString(locale, { hour12: false });
export const stamp = (ms) =>
  new Date(ms).toLocaleString(locale, { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });

/** Duración legible a partir de segundos. */
export function duration(seconds) {
  if (seconds === null || seconds === undefined) return "–";
  const s = Math.round(seconds);
  if (s < 120) return `${s} s`;
  const minutes = Math.round(s / 60);
  if (minutes < 120) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `${hours} h ${minutes % 60} min`;
  return `${Math.floor(hours / 24)} d ${hours % 24} h`;
}

export async function send(method, url, body) {
  const response = await fetch(url, {
    method, headers: { "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

export function diagnosisText(alarm) {
  if (alarm.outcome === "real") return `Falla real${alarm.cause ? ` · ${CAUSES[alarm.cause]}` : ""}`;
  if (alarm.outcome === "false") return "Falsa alarma";
  return null;
}
