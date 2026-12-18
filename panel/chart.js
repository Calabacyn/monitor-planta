import { clock, number, stamp } from "./common.js";

const NS = "http://www.w3.org/2000/svg";
const PAD = { top: 20, right: 10, bottom: 22 };
const tooltip = document.getElementById("tooltip");

function add(parent, name, className) {
  const node = document.createElementNS(NS, name);
  if (className) node.setAttribute("class", className);
  parent.append(node);
  return node;
}
function set(node, attributes) {
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
}

/**
 * Una variable en el tiempo. Datos: times, values y, si hay resumen, low/high (mínimo y máximo);
 * mean/reach para la franja normal; spans para sombrear las fallas; limit y unit.
 */
export function createChart(label) {
  const svg = document.createElementNS(NS, "svg");
  set(svg, { class: "plot", role: "img", "aria-label": label });
  const grid = add(svg, "path", "grid");
  const spans = add(svg, "g", "spans");
  const band = add(svg, "rect", "band");
  const range = add(svg, "path", "range");
  const limit = add(svg, "line", "limit");
  const limitText = add(svg, "text", "limit-text");
  const series = add(svg, "path", "series");
  const cross = add(svg, "line", "cross");
  const end = add(svg, "circle", "end");
  const from = add(svg, "text");
  const to = add(svg, "text", "right");
  end.setAttribute("r", 3.5);
  cross.style.display = "none";
  let data = null;
  let pointer = null;
  let height = 120;

  const hover = () => {
    if (!pointer || !data?.values.length) return;
    const box = svg.getBoundingClientRect();
    const i = data.nearest(pointer - box.left);
    const x = data.x(i);
    set(cross, { x1: x, x2: x, y1: PAD.top - 6, y2: height - PAD.bottom });
    cross.style.display = "";
    const main = document.createElement("b");
    main.textContent = `${number(data.values[i], data.unit)} ${data.unit}${data.low ? " promedio" : ""}`;
    const lines = [main];
    if (data.low) lines.push(`Mín. ${number(data.low[i], data.unit)} · máx. ${number(data.high[i], data.unit)}`, document.createElement("br"));
    lines.push(data.label(data.times[i]));
    tooltip.replaceChildren(...lines);
    tooltip.hidden = false;
    tooltip.style.left = `${Math.min(innerWidth - tooltip.offsetWidth - 8, Math.max(8, box.left + x + 12))}px`;
    tooltip.style.top = `${Math.max(8, box.top - tooltip.offsetHeight - 4)}px`;
  };
  const leave = () => {
    pointer = null;
    cross.style.display = "none";
    tooltip.hidden = true;
  };
  svg.addEventListener("pointermove", (event) => { pointer = event.clientX; hover(); });
  svg.addEventListener("pointerleave", leave);
  svg.addEventListener("pointercancel", leave);

  function update(d) {
    const { times, values, low, high, unit } = d;
    const width = svg.clientWidth || 300;
    height = svg.clientHeight || 120;
    svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
    let min = d.mean == null ? Infinity : d.mean - d.reach;
    let max = d.limit;
    for (const v of low ?? values) min = Math.min(min, v);
    for (const v of high ?? values) max = Math.max(max, v);
    if (min === Infinity) min = 0;
    const margin = (max - min) * 0.06 || 1;
    min -= margin;
    max += margin;
    const right = width - PAD.right;
    const bottom = height - PAD.bottom;
    const t0 = d.start ?? times[0];
    const t1 = d.end ?? times.at(-1);
    const span = Math.max(1, t1 - t0);
    const xt = (t) => ((t - t0) / span) * right;
    const x = (i) => (times.length < 2 && d.start == null ? right : xt(times[i]));
    const y = (v) => PAD.top + (1 - (v - min) / (max - min)) * (bottom - PAD.top);

    const columns = Array.from({ length: 5 }, (_, i) => `M${((right * (i + 1)) / 6).toFixed(1)} ${PAD.top - 6}V${bottom}`);
    grid.setAttribute("d", `${columns.join("")}M0 ${bottom}H${width}`);
    spans.replaceChildren(...(d.spans ?? []).map(([s, e]) => {
      const rect = document.createElementNS(NS, "rect");
      const a = Math.max(0, xt(s));
      const b = Math.min(right, xt(e ?? t1));
      set(rect, { x: a, width: Math.max(2, b - a), y: PAD.top - 6, height: bottom - PAD.top + 6 });
      return rect;
    }));
    band.style.display = d.mean == null ? "none" : "";
    if (d.mean != null) set(band, { x: 0, width: right, y: y(d.mean + d.reach), height: y(d.mean - d.reach) - y(d.mean + d.reach) });
    range.setAttribute("d", low
      ? `${high.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join("")}${
        low.map((v, i) => `L${x(low.length - 1 - i).toFixed(1)} ${y(low[low.length - 1 - i]).toFixed(1)}`).join("")}Z`
      : "");
    const limitY = y(d.limit);
    set(limit, { x1: 0, x2: right, y1: limitY, y2: limitY });
    limitText.textContent = `Límite ${d.limit.toLocaleString("es-AR")} ${unit}`;
    set(limitText, { x: 6, y: limitY - 5 });
    series.setAttribute("d", values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join(""));
    end.style.display = values.length && !low ? "" : "none";
    if (values.length) set(end, { cx: x(values.length - 1), cy: y(values.at(-1)) });
    const label = d.long ? stamp : clock;
    from.textContent = times.length ? label(t0) : "";
    to.textContent = times.length ? label(t1) : "";
    set(from, { x: 2, y: height - 6 });
    set(to, { x: right, y: height - 6 });

    const nearest = (px) => {
      let a = 0, b = values.length - 1;
      while (b - a > 1) {
        const middle = (a + b) >> 1;
        if (x(middle) < px) a = middle; else b = middle;
      }
      return px - x(a) < x(b) - px ? a : b;
    };
    data = { values, low, high, times, unit, x, nearest, label };
    hover();
  }
  return { svg, update };
}
