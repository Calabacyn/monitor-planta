// De dónde salen los datos. La planta en vivo (la API) y la corrida grabada (demo.json)
// ofrecen las mismas operaciones, así el resto del panel no distingue entre las dos.
import { send } from "./common.js";

const WINDOW = 300; // lecturas visibles en el monitor de la demo

/* En vivo */

export function liveSource(first) {
  const query = (params) => new URLSearchParams(Object.entries(params).filter(([, v]) => v != null && v !== ""));
  const period = (range) => {
    const until = new Date();
    return { since: new Date(until - range.seconds * 1000).toISOString(), until: until.toISOString() };
  };
  const get = async (url) => {
    const response = await fetch(url);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response;
  };
  return {
    demo: false,
    controls: first.controls,
    ranges: [
      { key: "24h", label: "24 horas", seconds: 86_400 },
      { key: "7d", label: "7 días", seconds: 7 * 86_400 },
      { key: "30d", label: "30 días", seconds: 30 * 86_400 },
    ],
    start(onData, onError) {
      onData(first);
      const tick = async () => {
        try {
          onData(await (await get("api/panel")).json());
        } catch (error) {
          onError(error);
        } finally {
          setTimeout(tick, 1000); // pase lo que pase, se sigue consultando
        }
      };
      setTimeout(tick, 1000);
    },
    async summary(range) {
      return (await get(`api/history?${query(period(range))}`)).json();
    },
    async series(machineId, range) {
      const p = period(range);
      const data = await (await get(`api/machines/${machineId}/series?${query(p)}`)).json();
      return { ...data, start: Date.parse(p.since), end: Date.parse(p.until) };
    },
    async alarms(range, { machine, diagnosis, offset }) {
      const response = await get(`api/alarms?${query({ ...period(range), machine, diagnosis, offset, limit: 50 })}`);
      return { items: await response.json(), total: Number(response.headers.get("X-Total-Count")) };
    },
    alarmsCsv: (range) => `api/alarms.csv?${query(period(range))}`,
    readingsCsv: (machineId, range) => `api/machines/${machineId}/readings.csv?${query(period(range))}`,
    diagnose: (id, body) => send("PUT", `api/alarms/${id}/diagnosis`, body),
    acknowledge: (id) => send("POST", `api/alarms/${id}/ack`),
    fault: (machineId, kind) => send("POST", "api/simulator/faults", { machineId, kind }),
  };
}

/* Corrida grabada: cada lectura representa un minuto */

export function demoSource(demo) {
  const origin = new Date().setHours(6, 0, 0, 0);
  const time = (i) => (i == null ? null : origin + i * 60_000);
  const alarmAt = (a, index) => {
    const past = (i) => (i != null && i <= index ? i : null);
    const diagnosed = past(a.diagnosedAt) !== null;
    return {
      ...a, level: past(a.criticalAt) === null ? "warning" : "critical", acknowledgedAt: null,
      openedAt: time(a.openedAt), criticalAt: time(past(a.criticalAt)), closedAt: time(past(a.closedAt)),
      outcome: diagnosed ? a.outcome : null, cause: diagnosed ? a.cause : null, note: null,
      diagnosedAt: diagnosed ? time(a.diagnosedAt) : null,
    };
  };
  const newest = (a, b) => Boolean(a.closedAt) - Boolean(b.closedAt) || b.openedAt - a.openedAt;
  let index = Math.min(520, demo.readings - 1);
  let timer = null;
  let emit = () => {};

  return {
    demo: true,
    controls: false,
    ranges: [{ key: "run", label: `Corrida completa (${Math.round(demo.readings / 60)} h)` }],
    start(onData) {
      emit = () => {
        const from = Math.max(0, index - WINDOW + 1);
        const times = Array.from({ length: index - from + 1 }, (_, k) => time(from + k));
        onData({
          now: time(index), learning: demo.learning, threshold: demo.threshold,
          machines: demo.machines.map((m) => ({
            ...m, times, lastReading: time(index),
            variables: m.variables.map((v) => {
              const known = index >= v.learnedAt;
              return { ...v, values: v.values.slice(from, index + 1), learned: Math.min(index + 1, demo.learning),
                mean: known ? v.mean : null, std: known ? v.std : null };
            }),
          })),
          alarms: demo.alarms.filter((a) => a.openedAt <= index).map((a) => alarmAt(a, index)).sort(newest).slice(0, 20),
        });
      };
      emit();
    },
    player: {
      last: demo.readings - 1,
      get index() { return index; },
      get playing() { return timer !== null; },
      seek(i) { index = i; emit(); },
      play() { timer ??= setInterval(() => { index = (index + 1) % demo.readings; emit(); }, 200); },
      pause() { clearInterval(timer); timer = null; },
    },
    // El historial de la demo muestra la corrida completa, ya diagnosticada.
    async summary() {
      return { since: time(0), until: time(demo.readings), ...demo.history };
    },
    async series(machineId) {
      const s = demo.history.series[machineId];
      const hours = s.variables[0].avg.length;
      return {
        ...s, bucket: 3600, start: time(0), end: time(demo.readings),
        times: Array.from({ length: hours }, (_, h) => time(h * 60 + 30)),
        failures: s.failures.map(([a, b]) => [time(a), time(b ?? demo.readings)]),
      };
    },
    async alarms(_range, { machine, diagnosis, offset = 0 }) {
      const all = demo.alarms.map((a) => alarmAt(a, Infinity))
        .filter((a) => !machine || a.machineId === machine)
        .filter((a) => !diagnosis || (diagnosis === "pending" ? !a.outcome && a.closedAt : a.outcome === diagnosis))
        .sort((a, b) => b.openedAt - a.openedAt);
      return { items: all.slice(offset, offset + 50), total: all.length };
    },
    alarmsCsv: () => null,
    readingsCsv: () => null,
  };
}
