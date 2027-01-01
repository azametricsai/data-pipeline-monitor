"use strict";
// Pipeline health page. Reads data/health.json (written by `python -m pipeline_monitor site`).

const $ = (s, el = document) => el.querySelector(s);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const fmt = new Intl.NumberFormat("en-CA");
const WORD = { pass: "Passed", warn: "Warning", fail: "Failed", closed: "Closed day" };
const ICON = {
  pass: '<svg viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>',
  warn: '<svg viewBox="0 0 24 24"><path d="M12 7v6.5M12 17.5v.01"/></svg>',
  fail: '<svg viewBox="0 0 24 24"><path d="M7 7l10 10M17 7 7 17"/></svg>',
};

const state = { days: 30, problems: "all" };
let H = null;
const charts = [];

function css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
function srcColor(name) { return css(`--s-${name}`); }

function parseDay(d) { const [y, m, dd] = d.split("-").map(Number); return new Date(y, m - 1, dd); }
function dayLabel(d, opts = { month: "short", day: "numeric" }) { return parseDay(d).toLocaleDateString("en-CA", opts); }
function longDay(d) { return dayLabel(d, { weekday: "long", month: "long", day: "numeric", year: "numeric" }); }
function clock(iso) {
  if (!iso) return "—";
  const [h, m] = iso.slice(11, 16).split(":").map(Number);
  return `${(h % 12) || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`;
}
function cellStatus(s) { return s.status === "pass" && s.rows_in === 0 ? "closed" : s.status; }
function shown() { return state.days ? H.runs.slice(-state.days) : H.runs; }
function srcMeta(name) { return H.sources.find((s) => s.name === name); }

// A pass where some files came in empty on purpose (Dec 25, Jan 1...) reads as a closed day, not "all clean".
function closedTitle(sources) {
  const shut = sources.filter((s) => s.status === "pass" && s.rows_in === 0).map((s) => s.title);
  if (!shut.length) return null;
  const open = sources.filter((s) => s.rows_in > 0).map((s) => s.title.toLowerCase());
  return {
    title: `Closed day: nothing expected from ${shut.join(" and ").toLowerCase()}`,
    detail: open.length ? `The ${open.join(" and ")} loaded as usual; the empty files passed their checks.`
      : "Every file came in empty, as expected, and passed its checks.",
  };
}

// ---------- hero ----------
function renderHero() {
  const last = H.runs[H.runs.length - 1];
  const runs = shown();
  const bad = Object.entries(last.sources).filter(([, s]) => s.status !== "pass");
  const closed = last.status === "pass" && closedTitle(Object.entries(last.sources).map(([n, s]) => ({ ...s, title: srcMeta(n).title })));
  const title = closed ? closed.title : last.status === "pass" ? "Every source loaded cleanly"
    : last.status === "warn" ? `Loaded, with ${bad.length === 1 ? "a warning" : "warnings"}`
    : `${bad.filter(([, s]) => s.status === "fail").map(([n]) => srcMeta(n).title).join(" and ")} not loaded`;
  const detail = closed ? closed.detail : last.status === "pass" ? "All checks passed on the latest run."
    : bad.map(([n, s]) => `${srcMeta(n).title}: ${s.issue}`).join(" · ");
  const ok = runs.filter((r) => r.status === "pass").length;
  const files = runs.flatMap((r) => Object.values(r.sources)).filter((s) => s.arrived_at);
  const onTime = files.filter((s) => s.arrived_at.slice(11, 16) <= "06:00").length;
  const missing = runs.flatMap((r) => Object.values(r.sources)).length - files.length;
  const rowsLast = Object.values(last.sources).reduce((a, s) => a + s.rows_loaded, 0);
  const rejected = runs.flatMap((r) => Object.values(r.sources)).reduce((a, s) => a + s.rows_rejected, 0);
  const span = state.days ? `last ${runs.length} runs` : `all ${runs.length} runs`;
  $("#hero").innerHTML = `
    <div class="verdict ${last.status}">
      <div class="big" aria-hidden="true">${ICON[last.status]}</div>
      <div>
        <p>Latest run · ${esc(longDay(last.date))}, 6:15 AM</p>
        <h2>${esc(title)}</h2>
        <p>${esc(detail)}</p>
      </div>
    </div>
    <div class="kpis">
      <div class="kpi"><div class="label">Clean runs</div><div class="value">${Math.round(ok / runs.length * 100)}%</div><div class="note">${ok} of ${span}</div></div>
      <div class="kpi"><div class="label">Files on time</div><div class="value">${Math.round(onTime / Math.max(files.length, 1) * 100)}%</div><div class="note">${missing ? `${missing} never arrived` : "none missing"}</div></div>
      <div class="kpi"><div class="label">Rows loaded</div><div class="value">${fmt.format(rowsLast)}</div><div class="note">on the latest run</div></div>
      <div class="kpi"><div class="label">Rows set aside</div><div class="value">${fmt.format(rejected)}</div><div class="note">bad rows, ${span}</div></div>
    </div>`;
}

// ---------- source cards ----------
function usual(name) {
  const vals = H.runs.slice(-15, -1).map((r) => r.sources[name]).filter((s) => s.status !== "fail" && s.rows_in > 0).map((s) => s.rows_in).sort((a, b) => a - b);
  return vals.length ? vals[Math.floor(vals.length / 2)] : null;
}

function renderSources() {
  const last = H.runs[H.runs.length - 1];
  const recent = H.runs.slice(-14);
  $("#sources").innerHTML = H.sources.map((m) => {
    const s = last.sources[m.name];
    const f = H.freshness[m.name];
    const u = usual(m.name);
    const late = s.arrived_at && s.arrived_at.slice(11, 16) > m.due;
    const covers = m.lag_days ? `orders of ${dayLabel(f.data_through)}` : dayLabel(f.data_through);
    const st = cellStatus(s);
    const issue = s.issue ? `<p class="issue ${s.status}">${esc(s.issue)}</p>`
      : st === "closed" ? `<p class="issue">Closed on ${esc(dayLabel(last.date))}: the file came in empty, as expected.</p>`
      : `<p class="issue">No problems found on the latest file.</p>`;
    return `<article class="card src" style="--c:${srcColor(m.name)}">
      <div class="row1">
        <div><h3>${esc(m.title)}</h3><p class="sys">${esc(m.system)} · ${esc(m.format)} file</p></div>
        <span class="pill ${st}">${WORD[st]}</span>
      </div>
      <dl>
        <dt>Arrived</dt><dd>${s.arrived_at ? `${clock(s.arrived_at)}${late ? " (late)" : ""}` : "did not arrive"}</dd>
        <dt>Rows loaded</dt><dd>${fmt.format(s.rows_loaded)}${u && st !== "closed" ? ` <span class="muted">/ usual ~${fmt.format(u)}</span>` : ""}</dd>
        <dt>Set aside</dt><dd>${fmt.format(s.rows_rejected)}</dd>
        <dt>Data up to</dt><dd>${f.data_through ? esc(covers) : "—"}${f.runs_behind ? ` (${f.runs_behind} run${f.runs_behind > 1 ? "s" : ""} behind)` : ""}</dd>
      </dl>
      ${issue}
      <div class="lights" aria-label="Last 14 runs: ${recent.map((r) => WORD[cellStatus(r.sources[m.name])]).join(", ")}">
        ${recent.map((r) => `<span class="${cellStatus(r.sources[m.name])}" data-tip="${esc(m.name)}|${r.date}"></span>`).join("")}
      </div>
      <div class="lights-cap"><span>${dayLabel(recent[0].date)}</span><span>last 14 runs</span><span>${dayLabel(last.date)}</span></div>
    </article>`;
  }).join("");
}

// ---------- lineage ----------
const LAYERS = [["source", "Source files"], ["staging", "Staging tables"], ["mart", "Report tables"]];
function nodeStatus(n) { return n.layer === "source" && n.status === "pass" && !n.rows ? "closed" : n.status; }

// On phones the lines are hidden, so each box says what it feeds.
function feeds(n) {
  const to = H.lineage.edges.filter(([a]) => a === n.id).map(([, b]) => b.split(".")[1].replace(/_/g, " "));
  return to.length ? `<span class="n-feeds">→ ${esc(to.join(", "))}</span>` : "";
}

function renderLineage() {
  const L = H.lineage;
  const box = $("#lineage");
  const order = { orders: 0, inventory: 1, shipments: 2, products: 3, daily_sales: 0, stock_cover: 1, deliveries: 2 };
  const key = (n) => order[n.id.split(/[.:]/).pop()] ?? 9;
  box.innerHTML = `<svg class="edges" aria-hidden="true"></svg>` + LAYERS.map(([layer, title]) => `
    <div class="layer"><h3>${title}</h3>${L.nodes.filter((n) => n.layer === layer).sort((a, b) => key(a) - key(b)).map((n) => {
      const src = n.layer === "source" ? n.id.split(":")[1] : null;
      const st = nodeStatus(n);
      const name = src ? n.label : n.id.split(".")[1].replace(/_/g, " ");
      const sub = src ? n.detail : n.id;
      const rows = n.layer === "source" ? `${fmt.format(n.rows)} rows in today's file` : `${fmt.format(n.rows)} rows`;
      return `<button type="button" class="node ${st}" data-node="${esc(n.id)}" data-tip="node|${esc(n.id)}"
          aria-label="${esc(name)}: ${WORD[st]}, ${esc(n.note)}" ${src ? `style="--c:${srcColor(src)}"` : ""}>
        <span class="n-top"><span class="dot" aria-hidden="true"></span><b>${esc(name)}</b></span>
        <code>${esc(sub).replace(/([_.])/g, "<wbr>$1")}</code><span class="n-rows">${rows}</span>${feeds(n)}</button>`;
    }).join("")}</div>`).join("");
  drawEdges();
}

function drawEdges() {
  const box = $("#lineage");
  const svg = box.querySelector(".edges");
  if (!svg || !H) return;
  const o = box.getBoundingClientRect();
  if (getComputedStyle(svg).display === "none") return;
  svg.setAttribute("viewBox", `0 0 ${o.width} ${o.height}`);
  const node = (id) => box.querySelector(`[data-node="${CSS.escape(id)}"]`);
  const st = Object.fromEntries(H.lineage.nodes.map((n) => [n.id, n.status]));
  svg.innerHTML = H.lineage.edges.map(([a, b]) => {
    const ra = node(a).getBoundingClientRect(), rb = node(b).getBoundingClientRect();
    const x1 = ra.right - o.left, y1 = ra.top - o.top + ra.height / 2, x2 = rb.left - o.left, y2 = rb.top - o.top + rb.height / 2;
    const m = (x1 + x2) / 2;
    const d = `M${x1},${y1} C${m},${y1} ${m},${y2} ${x2},${y2}`;
    return `<path d="${d}" class="e ${st[a] === "fail" ? "broken" : ""}" data-a="${esc(a)}" data-b="${esc(b)}"/>`;
  }).join("");
}

// Light up a box with everything upstream and downstream of it.
function tracePath(id) {
  const box = $("#lineage");
  if (!id) { box.classList.remove("tracing"); return; }
  const E = H.lineage.edges;
  const on = new Set([id]);
  const walk = (start, dir) => {
    const todo = [start];
    while (todo.length) {
      const x = todo.pop();
      for (const [a, b] of E) {
        const [from, to] = dir ? [a, b] : [b, a];
        if (from === x && !on.has(to)) { on.add(to); todo.push(to); }
      }
    }
  };
  walk(id, true); walk(id, false);
  box.classList.add("tracing");
  box.querySelectorAll(".node").forEach((n) => n.classList.toggle("lit", on.has(n.dataset.node)));
  box.querySelectorAll(".e").forEach((e) => e.classList.toggle("lit", on.has(e.dataset.a) && on.has(e.dataset.b)));
}
$("#lineage").addEventListener("pointerover", (e) => { const n = e.target.closest(".node"); tracePath(n && n.dataset.node); });
$("#lineage").addEventListener("pointerleave", () => tracePath(null));
$("#lineage").addEventListener("focusin", (e) => { const n = e.target.closest(".node"); tracePath(n && n.dataset.node); });
$("#lineage").addEventListener("focusout", () => tracePath(null));

// ---------- timeline ----------
function renderTimeline() {
  const runs = shown();
  const el = $("#timeline");
  el.style.setProperty("--n", runs.length);
  const head = `<span class="lab"></span>` + runs.map((r, i) => {
    const d = parseDay(r.date);
    const mark = i === 0 || d.getDate() === 1 ? d.toLocaleDateString("en-CA", { month: "short" }) : "";
    return `<span class="day ${d.getDay() === 1 ? "mon" : ""}" title="${esc(longDay(r.date))}">${mark || "&nbsp;"}<br>${d.getDate()}</span>`;
  }).join("");
  const row = (label, color, pick, key) => `<span class="lab">${color ? `<b style="--c:${color}"></b>` : ""}${esc(label)}</span>` +
    runs.map((r) => {
      const st = pick(r);
      return `<button type="button" class="cell ${st}" data-tip="${key}|${r.date}" aria-label="${esc(label)}, ${esc(dayLabel(r.date))}: ${WORD[st]}"><i></i></button>`;
    }).join("");
  el.innerHTML = head
    + row("Whole run", null, (r) => r.status, "run")
    + H.sources.map((m) => row(m.title, srcColor(m.name), (r) => cellStatus(r.sources[m.name]), m.name)).join("");
  const wrap = el.parentElement;
  wrap.scrollLeft = wrap.scrollWidth;  // newest days first in view on small screens
}

function tipFor(key) {
  const [name, date] = key.split("|");
  if (name === "node") {
    const n = H.lineage.nodes.find((x) => x.id === date);
    const ins = H.lineage.edges.filter(([, b]) => b === n.id).map(([a]) => a.replace(/^file:/, "file "));
    return `<b>${esc(n.id.replace(/^file:/, "file: "))}</b><div>${WORD[nodeStatus(n)]} · ${esc(n.note)}</div>
      <div class="muted">Latest run ${esc(dayLabel(H.lineage.run))}${ins.length ? ` · built from ${esc(ins.join(", "))}` : ""}</div>`;
  }
  const r = H.runs.find((x) => x.date === date);
  if (!r) return "";
  if (name === "run") {
    const lines = H.sources.map((m) => {
      const s = r.sources[m.name];
      return `<div>${esc(m.title)}: ${WORD[cellStatus(s)]}${s.issue ? ` <span class="muted">· ${esc(s.issue)}</span>` : ""}</div>`;
    }).join("");
    return `<b>${esc(longDay(date))}</b><div class="muted">Run took ${(r.duration_ms / 1000).toFixed(1)} s · ${r.problems} check${r.problems === 1 ? "" : "s"} not passed</div>${lines}`;
  }
  const s = r.sources[name];
  const m = srcMeta(name);
  return `<b>${esc(m.title)} · ${esc(dayLabel(date, { weekday: "short", month: "short", day: "numeric" }))}</b>
    <div>${WORD[cellStatus(s)]}${s.arrived_at ? ` · arrived ${clock(s.arrived_at)}` : " · file did not arrive"}</div>
    <div class="muted">${fmt.format(s.rows_loaded)} rows loaded${s.rows_rejected ? `, ${fmt.format(s.rows_rejected)} set aside` : ""}</div>
    ${s.issue ? `<div>${esc(s.issue)}</div>` : ""}`;
}

// ---------- rows per day (small multiples, one scale each) ----------
function renderRows() {
  charts.splice(0).forEach((c) => c.dispose());
  const runs = shown();
  const box = $("#rows");
  box.innerHTML = H.sources.map((m) => `<div class="mult" style="--c:${srcColor(m.name)}">
      <h3><b></b>${esc(m.title)}</h3><p class="meta" id="meta-${m.name}"></p>
      <div class="chart" id="chart-${m.name}" role="img"></div></div>`).join("");
  const text = css("--muted"), grid = css("--grid"), card = css("--card"), line = css("--line"), fg = css("--text");
  for (const m of H.sources) {
    const vals = runs.map((r) => {
      const s = r.sources[m.name];
      return s.status === "fail" || cellStatus(s) === "closed" ? null : s.rows_loaded;
    });
    // Closed days (an empty file that passed) break the line too, so the chart doesn't dive to 0 on Dec 25 or Jan 1.
    const shut = runs.map((r) => cellStatus(r.sources[m.name]) === "closed");
    const got = vals.filter((v) => v != null);
    const total = got.reduce((a, v) => a + v, 0);
    const fails = runs.filter((r) => r.sources[m.name].status === "fail").length;
    const closedN = shut.filter(Boolean).length;
    $(`#meta-${m.name}`).textContent = `${fmt.format(total)} rows in ${got.length} loads${fails ? ` · ${fails} day${fails > 1 ? "s" : ""} not loaded` : ""}${closedN ? ` · closed ${closedN} day${closedN > 1 ? "s" : ""}` : ""}`;
    const el = $(`#chart-${m.name}`);
    el.setAttribute("aria-label", `${m.title} rows loaded per day, ${fmt.format(Math.min(...got))} to ${fmt.format(Math.max(...got))}${fails ? `, ${fails} days not loaded` : ""}`);
    const c = echarts.init(el, null, { renderer: "svg" });
    const color = srcColor(m.name);
    c.setOption({
      animation: false,
      grid: { left: 40, right: 10, top: 10, bottom: 24 },
      tooltip: {
        trigger: "axis", backgroundColor: card, borderColor: line, textStyle: { color: fg, fontSize: 12 },
        axisPointer: { type: "line", lineStyle: { color: text, width: 1 } },
        formatter: (p) => {
          const r = runs[p[0].dataIndex];
          const s = r.sources[m.name];
          return `<b>${esc(dayLabel(r.date, { weekday: "short", month: "short", day: "numeric" }))}</b><br>${s.status === "fail" ? `Not loaded: ${esc(s.issue)}` : shut[p[0].dataIndex] ? "Closed day, nothing expected" : `${fmt.format(s.rows_loaded)} rows loaded`}`;
        },
      },
      xAxis: {
        type: "category", data: runs.map((r) => dayLabel(r.date)), boundaryGap: false,
        axisLine: { lineStyle: { color: line } }, axisTick: { show: false },
        axisLabel: { color: text, fontSize: 10.5, interval: Math.max(0, Math.ceil(runs.length / 5) - 1), hideOverlap: true },
      },
      yAxis: {
        type: "value", min: 0, splitNumber: 3, axisLabel: { color: text, fontSize: 10.5 },
        splitLine: { lineStyle: { color: grid } },
      },
      series: [{
        type: "line", data: vals, connectNulls: false, symbol: "circle", symbolSize: 5, showSymbol: runs.length <= 31,
        lineStyle: { width: 2, color }, itemStyle: { color, borderColor: card, borderWidth: 1 },
        areaStyle: { color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [{ offset: 0, color: color + "40" }, { offset: 1, color: color + "00" }]) },
        markLine: {
          silent: true, symbol: "none", label: { show: false },
          lineStyle: { color: css("--fail"), type: "dashed", width: 1.5 },
          data: [
            ...runs.map((r, i) => (r.sources[m.name].status === "fail" ? { xAxis: i } : null)).filter(Boolean),
            ...shut.map((c, i) => (c ? { xAxis: i, lineStyle: { color: text, type: "dotted", width: 1, opacity: 0.6 } } : null)).filter(Boolean),
          ],
        },
      }],
    });
    charts.push(c);
  }
}

// ---------- arrival times ----------
const mins = (iso) => { if (!iso) return null; const [h, m] = iso.slice(11, 16).split(":").map(Number); return h * 60 + m; };
const clockMin = (v) => { const h = Math.floor(v / 60), m = Math.round(v % 60); return `${(h % 12) || 12}:${String(m).padStart(2, "0")} ${h < 12 ? "AM" : "PM"}`; };
function renderArrivals() {
  const runs = shown();
  const [dh, dm] = H.sources[0].due.split(":").map(Number), due = dh * 60 + dm;   // same cut-off for every source
  const text = css("--muted"), grid = css("--grid"), card = css("--card"), line = css("--line"), fg = css("--text"), fail = css("--fail");
  const all = runs.flatMap((r) => H.sources.map((m) => mins(r.sources[m.name].arrived_at))).filter((v) => v != null);
  const lo = Math.floor(Math.min(due - 60, Math.min(...all) - 15) / 60) * 60;
  const hi = Math.ceil(Math.max(due + 120, Math.max(...all) + 20) / 60) * 60;
  const top = hi;   // where a file that never came is drawn

  $("#arr-sum").innerHTML = H.sources.map((m) => {
    const t = runs.map((r) => mins(r.sources[m.name].arrived_at));
    const got = t.filter((v) => v != null).sort((a, b) => a - b);
    const onTime = got.filter((v) => v <= due).length, missing = t.length - got.length;
    const median = got.length ? got[Math.floor(got.length / 2)] : null;
    return `<li style="--c:${srcColor(m.name)}"><b></b><span><strong>${esc(m.title)}</strong>
      ${onTime} of ${t.length} on time · usually ${median == null ? "—" : clockMin(median)}${got.length && got[got.length - 1] > due ? ` · latest ${clockMin(got[got.length - 1])}` : ""}${missing ? ` · <em>${missing} never came</em>` : ""}</span></li>`;
  }).join("");

  const el = $("#arrivals");
  el.setAttribute("aria-label", `Arrival time per day for ${H.sources.map((m) => m.title).join(", ")}, against the ${clockMin(due)} cut-off`);
  const c = echarts.init(el, null, { renderer: "svg" });
  const phone = innerWidth <= 640;
  c.setOption({
    animation: false,
    grid: { left: phone ? 58 : 66, right: phone ? 8 : 16, top: 14, bottom: 26 },
    legend: { show: false },
    tooltip: {
      trigger: "axis", backgroundColor: card, borderColor: line, textStyle: { color: fg, fontSize: 12 }, confine: true,
      axisPointer: { type: "line", lineStyle: { color: text, width: 1 } },
      formatter: (p) => {
        const r = runs[p[0].dataIndex];
        return `<b>${esc(dayLabel(r.date, { weekday: "short", month: "short", day: "numeric" }))}</b><br>` + H.sources.map((m) => {
          const v = mins(r.sources[m.name].arrived_at);
          const dot = `<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:${srcColor(m.name)};margin-right:6px"></span>`;
          return `${dot}${esc(m.title)}: ${v == null ? `<b style="color:${fail}">never came</b>` : `<b>${clockMin(v)}</b>${v > due ? ` <span style="color:${fail}">late ${v - due} min</span>` : ""}`}`;
        }).join("<br>");
      },
    },
    xAxis: {
      type: "category", data: runs.map((r) => dayLabel(r.date)), boundaryGap: false,
      axisLine: { lineStyle: { color: line } }, axisTick: { show: false },
      axisLabel: { color: text, fontSize: 10.5, interval: Math.max(0, Math.ceil(runs.length / (phone ? 4 : 8)) - 1), hideOverlap: true },
    },
    yAxis: {
      type: "value", min: lo, max: hi, interval: 60, inverse: false,
      axisLabel: { color: text, fontSize: 10.5, formatter: (v) => clockMin(v) },
      splitLine: { lineStyle: { color: grid } },
    },
    series: H.sources.map((m, i) => {
      const color = srcColor(m.name);
      return {
        name: m.title, type: "line", data: runs.map((r) => mins(r.sources[m.name].arrived_at)), connectNulls: false,
        symbol: "circle", symbolSize: runs.length <= 31 ? 6 : 4, lineStyle: { width: 1.6, color, opacity: .85 },
        itemStyle: { color, borderColor: card, borderWidth: 1 },
        markLine: i ? undefined : {
          silent: true, symbol: "none",
          lineStyle: { color: fail, type: "dashed", width: 1.5 },
          label: { formatter: `Due ${clockMin(due)}`, position: "insideStartTop", color: fail, fontSize: 11 },
          data: [{ yAxis: due }],
        },
      };
    }).concat(H.sources.map((m) => ({
      name: `${m.title} missing`, type: "scatter", symbol: "path://M2 0L5 3L8 0L10 2L7 5L10 8L8 10L5 7L2 10L0 8L3 5L0 2Z", symbolSize: 10,
      itemStyle: { color: srcColor(m.name) }, z: 5,
      data: runs.map((r, i) => (r.sources[m.name].arrived_at ? null : [i, top - 8])).filter(Boolean),
    }))),
  });
  charts.push(c);
}

// ---------- marts ----------
const money = new Intl.NumberFormat("en-CA", { style: "currency", currency: "CAD", maximumFractionDigits: 0 });
let martCharts = [];
function renderMarts() {
  martCharts.splice(0).forEach((c) => c.dispose());
  const M = H.marts;
  const text = css("--muted"), grid = css("--grid"), card = css("--card"), line = css("--line"), fg = css("--text"), acc = css("--s-orders");
  const tooltip = { backgroundColor: card, borderColor: line, textStyle: { color: fg, fontSize: 12 }, confine: true };

  // One bar per run day; a day with no orders in the mart (closed, or the file failed) stays empty.
  const runs = shown(), from = runs[0].date;
  const byDay = new Map(M.daily_sales.map((d) => [d.date, d]));
  const sales = runs.map((r) => byDay.get(r.date) || { date: r.date, revenue: null, reason: r.sources.orders.status === "fail" ? "orders file not loaded" : "closed day" });
  const sum = sales.reduce((a, d) => a + (d.revenue || 0), 0);
  $("#m-sales-sum").textContent = `· ${money.format(sum)} over ${sales.length} days`;
  const c1 = echarts.init($("#m-sales"), null, { renderer: "svg" });
  $("#m-sales").setAttribute("aria-label", `Sales per day from ${dayLabel(from)}: ${money.format(sum)} in total`);
  c1.setOption({
    animation: false, grid: { left: 52, right: 10, top: 10, bottom: 24 },
    tooltip: { ...tooltip, trigger: "axis", axisPointer: { type: "shadow" },
      formatter: (p) => { const d = sales[p[0].dataIndex];
        const when = `<b>${esc(dayLabel(d.date, { weekday: "short", month: "short", day: "numeric" }))}</b><br>`;
        return d.revenue == null ? `${when}No sales in the mart: ${d.reason}` : `${when}${money.format(d.revenue)} · ${fmt.format(d.orders)} orders · ${fmt.format(d.units)} units`; } },
    xAxis: { type: "category", data: sales.map((d) => dayLabel(d.date)), axisLine: { lineStyle: { color: line } }, axisTick: { show: false },
      axisLabel: { color: text, fontSize: 10.5, hideOverlap: true } },
    yAxis: { type: "value", splitNumber: 3, axisLabel: { color: text, fontSize: 10.5, formatter: (v) => v >= 1000 ? `$${v / 1000}k` : `$${v}` },
      splitLine: { lineStyle: { color: grid } } },
    series: [{ type: "bar", data: sales.map((d) => d.revenue), barMaxWidth: 16, itemStyle: { color: acc, borderRadius: [3, 3, 0, 0] },
      markPoint: { symbol: "circle", symbolSize: 6, silent: true, itemStyle: { color: css("--fail") }, label: { show: false },
        data: sales.map((d, i) => (d.reason === "orders file not loaded" ? { coord: [i, 0] } : null)).filter(Boolean) } }],
  });
  martCharts.push(c1);

  const del = M.deliveries.slice().sort((a, b) => b.on_time_rate - a.on_time_rate);
  const c2 = echarts.init($("#m-carriers"), null, { renderer: "svg" });
  $("#m-carriers").setAttribute("aria-label", del.map((d) => `${d.carrier} ${(d.on_time_rate * 100).toFixed(1)}% on time`).join(", "));
  c2.setOption({
    animation: false, grid: { left: 8, right: 54, top: 4, bottom: 4, containLabel: true },
    tooltip: { ...tooltip, trigger: "item", formatter: (p) => { const d = del[p.dataIndex];
      return `<b>${esc(d.carrier)}</b><br>${fmt.format(d.on_time)} on time, ${fmt.format(d.late)} late<br><span class="muted">${fmt.format(d.shipments)} shipments in all</span>`; } },
    xAxis: { type: "value", min: 0, max: 1, show: false },
    yAxis: { type: "category", inverse: true, data: del.map((d) => d.carrier), axisLine: { show: false }, axisTick: { show: false },
      axisLabel: { color: fg, fontSize: 12 } },
    series: [{ type: "bar", data: del.map((d) => d.on_time_rate), barWidth: 14,
      itemStyle: { color: (p) => (p.value >= 0.93 ? css("--pass") : p.value >= 0.88 ? css("--warn") : css("--fail")), borderRadius: 7 },
      label: { show: true, position: "right", color: fg, fontSize: 12, formatter: (p) => `${(p.value * 100).toFixed(1)}%` } }],
  });
  martCharts.push(c2);

  const sc = M.stock_cover;
  $("#m-snap").textContent = sc.snapshot ? `· stock count of ${dayLabel(sc.snapshot)}` : "";
  const top = Math.max(14, ...sc.lowest.map((x) => x.days_of_cover));
  $("#m-cover").innerHTML = sc.lowest.slice(0, 6).map((x) => {
    const lvl = x.days_of_cover < 3 ? "fail" : x.days_of_cover < 7 ? "warn" : "pass";
    return `<li><div class="cv-name"><b>${esc(x.name)}</b><span class="muted">${esc(x.warehouse)} · ${esc(x.sku)} · ${fmt.format(x.available)} available</span></div>
      <div class="cv-bar ${lvl}"><i style="width:${Math.min(100, x.days_of_cover / top * 100).toFixed(1)}%"></i></div>
      <span class="cv-days">${x.days_of_cover.toFixed(1)} days</span></li>`;
  }).join("");
}

// ---------- problems table ----------
let problemRows = [];

// A cell that starts with = + - @ would run as a formula in Excel; a leading ' keeps it text.
function csvCell(v) {
  let t = v == null ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(t)) t = "'" + t;
  return /[",\n\r]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
}

function problemsCsv(rows) {
  const head = ["run_date", "source", "result", "reason", "arrived_at", "rows_in", "rows_loaded", "rows_set_aside"];
  const body = rows.map(({ r, m, s }) => [r.date, m.name, s.status === "fail" ? "not loaded" : "warning", s.issue,
    s.arrived_at || "", s.rows_in, s.rows_loaded, s.rows_rejected]);
  return [head, ...body].map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
}

function downloadProblems() {
  if (!problemRows.length) return;
  const dates = problemRows.map((x) => x.r.date).sort();
  const kind = state.problems === "all" ? "checks" : state.problems === "fail" ? "failed" : "warnings";
  const name = `halden-${kind}-${dates[0]}-to-${dates[dates.length - 1]}.csv`;
  const url = URL.createObjectURL(new Blob(["\ufeff" + problemsCsv(problemRows)], { type: "text/csv;charset=utf-8" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  $("#pb-saved").textContent = `Saved ${name} (${problemRows.length} row${problemRows.length === 1 ? "" : "s"}).`;
}

function renderProblems() {
  const runs = shown().slice().reverse();
  const rows = [];
  for (const r of runs) for (const m of H.sources) {
    const s = r.sources[m.name];
    if (s.status === "pass" || (state.problems !== "all" && s.status !== state.problems)) continue;
    rows.push({ r, m, s });
  }
  problemRows = rows;
  $("#pb-saved").textContent = "";
  $("#pb-csv").disabled = !rows.length;
  $("#problems").innerHTML = rows.length ? `<thead><tr><th>Run</th><th>Source</th><th>Result</th><th>Reason</th><th>Rows loaded</th></tr></thead><tbody>${
    rows.map(({ r, m, s }) => `<tr data-run="${r.date}/${m.name}" title="Open the run of ${esc(dayLabel(r.date))}">
      <td class="when" data-h="Run"><a href="#run/${r.date}/${m.name}">${esc(dayLabel(r.date, { weekday: "short", month: "short", day: "numeric" }))}</a></td>
      <td data-h="Source"><span class="srcname"><b style="--c:${srcColor(m.name)}"></b>${esc(m.title)}</span></td>
      <td data-h="Result"><span class="pill ${s.status}">${s.status === "fail" ? "Not loaded" : "Warning"}</span></td>
      <td class="why" data-h="Reason">${esc(s.issue)}</td>
      <td class="num" data-h="Rows loaded">${fmt.format(s.rows_loaded)}${s.rows_rejected ? ` <span class="muted">(${fmt.format(s.rows_rejected)} set aside)</span>` : ""}</td>
    </tr>`).join("")}</tbody>` : `<tbody><tr><td class="empty">Nothing to show: every check passed in this range.</td></tr></tbody>`;
}

// ---------- file columns ----------
function renderColumns() {
  if (!H.columns) return;
  $("#cols").innerHTML = H.columns.map((c) => {
    const m = srcMeta(c.name);
    const touched = new Set(c.changes.flatMap((x) => x.missing));
    const list = c.changes.slice().reverse().map((x) => {
      const what = x.renamed
        ? `<code>${esc(x.renamed[0])}</code> came in as <code>${esc(x.renamed[1])}</code> <span class="muted">(looks renamed)</span>`
        : [x.missing.length ? `missing ${x.missing.map((k) => `<code>${esc(k)}</code>`).join(", ")}` : "",
           x.extra.length ? `new ${x.extra.map((k) => `<code>${esc(k)}</code>`).join(", ")}` : ""].filter(Boolean).join(" · ");
      return `<li><a href="#run/${x.date}/${c.name}">${esc(dayLabel(x.date, { weekday: "short", month: "short", day: "numeric" }))}</a>
        <span class="what">${what}</span>
        <span class="pill ${x.status}">${x.status === "fail" ? "Not loaded" : x.status === "warn" ? "Loaded, extra ignored" : "Loaded"}</span></li>`;
    }).join("");
    return `<div class="col-src" style="--c:${srcColor(c.name)}">
      <div class="col-head"><h3><b></b>${esc(m.title)}</h3>
        <span class="col-score">${c.files ? `<strong>${fmt.format(c.matched)}</strong> of ${fmt.format(c.files)} files as expected` : "no files yet"}</span></div>
      <ul class="chips" aria-label="Expected columns">${c.expected.map((k) => `<li class="${touched.has(k) ? "hit" : ""}">${esc(k)}</li>`).join("")}</ul>
      ${list ? `<ul class="col-changes">${list}</ul>` : `<p class="meta">Same columns on every file.</p>`}
    </div>`;
  }).join("");
}

// ---------- one run (#run/<date>) ----------
const runCache = new Map();
const CHECK_ICON = { pass: ICON.pass, warn: ICON.warn, fail: ICON.fail };
let overviewScroll = 0;

function loadRun(date) {
  if (!runCache.has(date)) runCache.set(date, fetch(`runs/${date}.json`).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); }));
  return runCache.get(date);
}

// "unknown SKU 'BEV-1O1'" and "unknown SKU 'SNK-299'" count as the same kind of problem.
function reasonKind(why) {
  const k = why.replace(/\s*'[^']*'/g, "").replace(/-?\d+(\.\d+)?$/, "").trim();
  return /^\w+$/.test(k) ? `bad ${k}` : k;
}

function rejectedTable(s) {
  if (!s.rejected.length) return "";
  const cols = Object.keys(s.rejected[0].row);
  const kinds = new Map();
  s.rejected.forEach((x) => kinds.set(reasonKind(x.reason), (kinds.get(reasonKind(x.reason)) || 0) + 1));
  const more = s.rows_rejected - s.rejected.length;
  return `<div class="rej">
    <h4>Rows set aside <span class="muted">${fmt.format(s.rows_rejected)}</span></h4>
    <ul class="kinds">${[...kinds].sort((a, b) => b[1] - a[1]).map(([k, n]) => `<li>${esc(k)} <b>${n}</b></li>`).join("")}</ul>
    <div class="table-wrap rej-wrap" tabindex="0" aria-label="Rows set aside from ${esc(s.file)}"><table class="rej-table">
      <thead><tr><th>Why</th>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${s.rejected.map((x) => `<tr><td class="why">${esc(x.reason)}</td>${cols.map((c) => {
        const v = x.row[c];
        const bad = v === "" || v == null || x.reason.includes(String(v)) && String(v).length > 1;
        return `<td class="${bad ? "bad" : ""}">${v === "" || v == null ? "<i>blank</i>" : esc(v)}</td>`;
      }).join("")}</tr>`).join("")}</tbody></table></div>
    ${more > 0 ? `<p class="meta">Showing the first ${s.rejected.length}; the warehouse keeps all ${fmt.format(s.rows_rejected)} in ops.rejected_rows.</p>` : ""}
  </div>`;
}

function sourceBlock(s) {
  const st = cellStatus(s);
  const late = s.arrived_at && s.arrived_at.slice(11, 16) > s.due;
  return `<article class="card run-src" id="run-${esc(s.name)}" style="--c:${srcColor(s.name)}">
    <div class="row1">
      <div><h3>${esc(s.title)}</h3><p class="sys"><code>${esc(s.file)}</code> · ${esc(s.system)}, ${esc(s.format)}</p></div>
      <span class="pill ${s.status}">${st === "closed" ? "Closed day" : WORD[s.status]}</span>
    </div>
    <dl class="facts">
      <div><dt>Arrived</dt><dd>${s.arrived_at ? `${clock(s.arrived_at)}${late ? " <span class=\"late\">late</span>" : ""}` : "did not arrive"}</dd></div>
      <div><dt>Rows in file</dt><dd>${fmt.format(s.rows_in)}</dd></div>
      <div><dt>Loaded</dt><dd>${fmt.format(s.rows_loaded)}</dd></div>
      <div><dt>Set aside</dt><dd>${fmt.format(s.rows_rejected)}</dd></div>
    </dl>
    <h4>Checks</h4>
    <ol class="checks">${s.checks.map((c) => `<li class="${c.status}"><span class="ck" aria-label="${WORD[c.status]}">${CHECK_ICON[c.status]}</span>
      <b>${esc(c.name)}</b><span>${esc(c.detail)}</span></li>`).join("")}</ol>
    ${s.status === "fail" && s.checks.length && s.checks[s.checks.length - 1].status === "fail"
      ? `<p class="stopped">Checks stop at the first failure, so the file was not loaded and the rest weren't run. Staging keeps the earlier days.</p>` : ""}
    ${s.next_steps && s.next_steps.length ? `<div class="todo"><h4>What to do</h4><ul>${s.next_steps.map((t) =>
      `<li>${esc(t).replace(/`([^`]+)`/g, "<code>$1</code>")}</li>`).join("")}</ul></div>` : ""}
    ${rejectedTable(s)}
  </article>`;
}

async function renderRun(date, focus) {
  const view = $("#run");
  const i = H.runs.findIndex((r) => r.date === date);
  if (i < 0) { location.hash = ""; return; }
  const prev = H.runs[i - 1], next = H.runs[i + 1];
  const nav = `<nav class="run-nav" aria-label="Runs">
      <a class="back" href="#">← All runs</a>
      <span class="step">
        ${prev ? `<a href="#run/${prev.date}" rel="prev" aria-label="Previous run, ${esc(longDay(prev.date))}">‹ ${esc(dayLabel(prev.date))}</a>` : `<span class="off">‹</span>`}
        ${next ? `<a href="#run/${next.date}" rel="next" aria-label="Next run, ${esc(longDay(next.date))}">${esc(dayLabel(next.date))} ›</a>` : `<span class="off">›</span>`}
      </span></nav>`;
  view.innerHTML = nav + `<div class="card"><p class="muted">Loading the run of ${esc(longDay(date))}…</p></div>`;
  let log;
  try { log = await loadRun(date); } catch (e) {
    view.innerHTML = nav + `<div class="card"><p>Couldn't load runs/${esc(date)}.json.</p></div>`; return;
  }
  if (location.hash !== `#run/${date}` && !location.hash.startsWith(`#run/${date}/`)) return;  // moved on while loading
  const summary = H.runs[i];
  const checks = log.sources.flatMap((s) => s.checks);
  const failed = checks.filter((c) => c.status !== "pass").length;
  const closed = log.status === "pass" && closedTitle(log.sources);
  const title = closed ? closed.title : log.status === "pass" ? "Every source loaded cleanly"
    : log.status === "warn" ? "Loaded, with warnings"
    : `${log.sources.filter((s) => s.status === "fail").map((s) => s.title).join(" and ")} not loaded`;
  const marts = Object.entries(log.marts || {}).map(([m, n]) => `<li><code>marts.${esc(m)}</code><span>${fmt.format(n)} rows</span></li>`).join("");
  view.innerHTML = nav + `
    <div class="card run-head">
      <div class="verdict ${log.status}">
        <div class="big" aria-hidden="true">${ICON[log.status]}</div>
        <div>
          <p>Run of ${esc(longDay(date))} · scheduled ${clock(log.scheduled_for)}</p>
          <h2>${esc(title)}</h2>
          <p>${checks.length - failed} of ${checks.length} checks passed · took ${(log.duration_ms / 1000).toFixed(1)} s</p>
        </div>
      </div>
      <div class="kpis three">
        <div class="kpi"><div class="label">Rows loaded</div><div class="value">${fmt.format(log.sources.reduce((a, s) => a + s.rows_loaded, 0))}</div><div class="note">across ${log.sources.length} files</div></div>
        <div class="kpi"><div class="label">Rows set aside</div><div class="value">${fmt.format(log.sources.reduce((a, s) => a + s.rows_rejected, 0))}</div><div class="note">kept in ops.rejected_rows</div></div>
        <div class="kpi"><div class="label">Checks not passed</div><div class="value">${summary.problems}</div><div class="note">${summary.problems ? "see the sources below" : "nothing to look at"}</div></div>
      </div>
    </div>
    <div class="run-grid">${log.sources.map(sourceBlock).join("")}</div>
    ${marts ? `<div class="card run-marts"><h3>Report tables after this run</h3><p class="meta">Rebuilt from everything in staging up to this day.</p><ul>${marts}</ul></div>` : ""}`;
  document.title = `Run ${dayLabel(date)} · Pipeline health · Halden Supply Co. (sample data)`;
  const target = focus && $(`#run-${CSS.escape(focus)}`);
  if (target) target.scrollIntoView({ block: "start" }); else scrollTo(0, 0);
}

function route() {
  const m = location.hash.match(/^#run\/(\d{4}-\d{2}-\d{2})(?:\/(\w+))?$/);
  const wasRun = document.body.dataset.view === "run";
  tip.hidden = true;
  if (m) {
    if (!wasRun) overviewScroll = scrollY;
    document.body.dataset.view = "run";
    $("#run").hidden = false;
    renderRun(m[1], m[2]);
  } else {
    document.body.dataset.view = "overview";
    $("#run").hidden = true;
    $("#run").innerHTML = "";
    document.title = "Pipeline health · Halden Supply Co. (sample data)";
    if (wasRun) {
      charts.concat(martCharts).forEach((c) => c.resize()); drawEdges();
      scrollTo(0, overviewScroll);
    }
  }
}
addEventListener("hashchange", route);
addEventListener("keydown", (e) => {
  if (document.body.dataset.view !== "run" || e.altKey || e.ctrlKey || e.metaKey) return;
  if (e.target.closest("input, textarea, select")) return;
  const a = e.key === "ArrowLeft" ? $('#run a[rel="prev"]') : e.key === "ArrowRight" ? $('#run a[rel="next"]') : null;
  if (a) { location.hash = a.getAttribute("href"); e.preventDefault(); }
  if (e.key === "Escape") location.hash = "";
});

// Squares on the timeline and the source cards, and days in the problems table, open the run.
document.addEventListener("click", (e) => {
  const t = e.target.closest(".cell[data-tip], .lights span[data-tip], tr[data-run]");
  if (!t) return;
  if (t.dataset.run) { location.hash = `#run/${t.dataset.run}`; return; }
  const [name, date] = t.dataset.tip.split("|");
  location.hash = name === "run" ? `#run/${date}` : `#run/${date}/${name}`;
});

// ---------- tooltip ----------
const tip = $("#tip");
function showTip(target, x, y) {
  const html = tipFor(target.dataset.tip);
  if (!html) return;
  tip.innerHTML = html;
  tip.hidden = false;
  const w = tip.offsetWidth, h = tip.offsetHeight;
  let left = x + 14, top = y + 14;
  if (left + w > innerWidth - 8) left = Math.max(8, x - w - 14);
  if (top + h > innerHeight - 8) top = Math.max(8, y - h - 14);
  tip.style.left = left + "px";
  tip.style.top = top + "px";
}
document.addEventListener("pointermove", (e) => {
  const t = e.target.closest("[data-tip]");
  if (t) showTip(t, e.clientX, e.clientY); else tip.hidden = true;
});
document.addEventListener("focusin", (e) => {
  const t = e.target.closest("[data-tip]");
  if (!t) { tip.hidden = true; return; }
  const b = t.getBoundingClientRect();
  showTip(t, b.right, b.bottom);
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape") tip.hidden = true; });
addEventListener("scroll", () => { tip.hidden = true; }, { passive: true });

// ---------- controls ----------
function pressed(group, btn) { group.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === btn))); }
$("#range").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  state.days = Number(b.dataset.days);
  pressed($("#range"), b);
  renderHero(); renderTimeline(); renderRows(); renderArrivals(); renderMarts(); renderProblems();
});
$("#pb-csv").addEventListener("click", downloadProblems);
$("#pb-filter").addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  state.problems = b.dataset.st;
  pressed($("#pb-filter"), b);
  renderProblems();
});
function themeButton() {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  $("#theme").setAttribute("aria-label", `Switch to ${next} theme`);
}
$("#theme").addEventListener("click", () => {
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem("dpm-theme", next); } catch (e) {}
  themeButton();
  renderSources(); renderLineage(); renderTimeline(); renderRows(); renderArrivals(); renderMarts(); renderColumns(); renderProblems();
  if (document.body.dataset.view === "run") route();
});
let resizeT;
addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(() => { charts.concat(martCharts).forEach((c) => c.resize()); drawEdges(); }, 120); });

fetch("data/health.json").then((r) => r.json()).then((h) => {
  H = h;
  $("#company").textContent = h.company.replace(/ \(sample data\)$/, "");
  $("#built").textContent = `Updated ${dayLabel(h.built_at.slice(0, 10))}, ${clock(h.built_at)}`;
  themeButton();
  renderHero(); renderSources(); renderLineage(); renderTimeline(); renderRows(); renderArrivals(); renderMarts(); renderColumns(); renderProblems();
  route();
}).catch(() => {
  $("#hero").innerHTML = `<p>Couldn't load data/health.json. Build the page with <code>python -m pipeline_monitor site</code>.</p>`;
});
