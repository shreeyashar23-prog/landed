// Tiny hand-rolled SVG charts. No libraries: every axis, path and tooltip is here.
"use strict";

const SVGNS = "http://www.w3.org/2000/svg";

function svgEl(tag, attrs = {}, parent) {
  const n = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
  if (parent) parent.appendChild(n);
  return n;
}

function niceTicks(lo, hi, count = 5) {
  const span = hi - lo || 1;
  const step0 = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(step0)));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= count) || 10 * mag;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(10));
  return out;
}

const Tip = {
  show(html, ev) {
    const t = document.getElementById("tip");
    t.innerHTML = html; // callers build html only from numbers and our own labels
    t.hidden = false;
    const x = Math.min(ev.clientX + 14, window.innerWidth - t.offsetWidth - 8);
    const y = ev.clientY + 14 + t.offsetHeight > window.innerHeight ? ev.clientY - t.offsetHeight - 10 : ev.clientY + 14;
    t.style.left = x + "px";
    t.style.top = y + "px";
  },
  hide() { document.getElementById("tip").hidden = true; },
};

// opts: { series: [{name, points: [[x, y]], color, width, opacity, dash, label}],
//         bands: [{lo: [[x,y]], hi: [[x,y]], color, opacity}],
//         xDate: bool, xFmt, yFmt, yMin, yMax, tooltip(x) -> html, hline: {y, label} }
function lineChart(el, opts) {
  el.replaceChildren();
  const W = el.clientWidth || 800, H = el.clientHeight || 300;
  const m = { t: 12, r: opts.rightPad ?? 110, b: 26, l: 52 };
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}` }, el);
  const all = [...opts.series.flatMap((s) => s.points), ...(opts.bands || []).flatMap((b) => [...b.lo, ...b.hi])];
  const xs = all.map((p) => +p[0]), ys = all.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs);
  let y0 = opts.yMin ?? Math.min(...ys), y1 = opts.yMax ?? Math.max(...ys);
  const pad = (y1 - y0) * 0.06 || 1;
  if (opts.yMin === undefined) y0 -= pad;
  if (opts.yMax === undefined) y1 += pad;
  const X = (v) => m.l + ((+v - x0) / (x1 - x0 || 1)) * (W - m.l - m.r);
  const Y = (v) => H - m.b - ((v - y0) / (y1 - y0 || 1)) * (H - m.t - m.b);

  const grid = svgEl("g", { class: "grid" }, svg);
  for (const t of niceTicks(y0, y1, 5)) {
    svgEl("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t) }, grid);
    svgEl("text", { x: m.l - 8, y: Y(t) + 4, "text-anchor": "end" }, svg).textContent = (opts.yFmt || String)(t);
  }
  const xt = opts.xDate ? dateTicks(x0, x1) : niceTicks(x0, x1, 6);
  for (const t of xt) {
    svgEl("text", { x: X(t), y: H - 6, "text-anchor": "middle" }, svg).textContent = (opts.xFmt || String)(t);
  }
  svgEl("line", { x1: m.l, x2: W - m.r, y1: H - m.b, y2: H - m.b, stroke: "#cfc9bc" }, svg);

  for (const b of opts.bands || []) {
    const d = b.hi.map((p, i) => `${i ? "L" : "M"}${X(p[0])},${Y(p[1])}`).join("") +
      [...b.lo].reverse().map((p) => `L${X(p[0])},${Y(p[1])}`).join("") + "Z";
    svgEl("path", { d, fill: b.color, opacity: b.opacity ?? 0.15, stroke: "none" }, svg);
  }
  if (opts.hline) {
    svgEl("line", { x1: m.l, x2: W - m.r, y1: Y(opts.hline.y), y2: Y(opts.hline.y), stroke: "#1c1b19", "stroke-dasharray": "4 4", "stroke-width": 1 }, svg);
    svgEl("text", { x: W - m.r + 6, y: Y(opts.hline.y) + 4, class: "lbl" }, svg).textContent = opts.hline.label;
  }
  // keep lines that leave the y-range (e.g. a $15 fee on a $100 transfer) inside the plot
  const clipId = "clip" + Math.random().toString(36).slice(2, 8);
  const clip = svgEl("clipPath", { id: clipId }, svgEl("defs", {}, svg));
  svgEl("rect", { x: m.l, y: m.t - 2, width: W - m.l - m.r + 2, height: H - m.t - m.b + 2 }, clip);
  const plot = svgEl("g", { "clip-path": `url(#${clipId})` }, svg);
  const labels = [];
  for (const s of opts.series) {
    const d = s.points.map((p, i) => `${i ? "L" : "M"}${X(p[0]).toFixed(1)},${Y(p[1]).toFixed(1)}`).join("");
    svgEl("path", { d, fill: "none", stroke: s.color, "stroke-width": s.width ?? 2, opacity: s.opacity ?? 1,
      "stroke-dasharray": s.dash || "", "stroke-linejoin": "round" }, plot);
    if (s.label) {
      const last = s.points[s.points.length - 1];
      labels.push({ y: Math.min(Math.max(Y(last[1]), m.t), H - m.b), text: s.label, x: X(last[0]) });
    }
  }
  // direct labels at line ends, nudged apart so they never overlap
  labels.sort((a, b) => a.y - b.y);
  for (let i = 1; i < labels.length; i++) labels[i].y = Math.max(labels[i].y, labels[i - 1].y + 14);
  for (const l of labels) svgEl("text", { x: l.x + 6, y: l.y + 4, class: "lbl" }, svg).textContent = l.text;

  if (opts.tooltip) {
    const cross = svgEl("line", { y1: m.t, y2: H - m.b, stroke: "#1c1b19", "stroke-width": 1, opacity: 0 }, svg);
    const hit = svgEl("rect", { x: m.l, y: m.t, width: W - m.l - m.r, height: H - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", (ev) => {
      const r = svg.getBoundingClientRect();
      const px = ((ev.clientX - r.left) / r.width) * W;
      const xv = x0 + ((px - m.l) / (W - m.l - m.r)) * (x1 - x0);
      const snapped = opts.snap ? opts.snap(xv) : xv;
      cross.setAttribute("x1", X(snapped)); cross.setAttribute("x2", X(snapped));
      cross.setAttribute("opacity", 0.35);
      Tip.show(opts.tooltip(snapped), ev);
    });
    hit.addEventListener("mouseleave", () => { cross.setAttribute("opacity", 0); Tip.hide(); });
  }
  return { X, Y, svg };
}

function dateTicks(t0, t1) {
  const y0 = new Date(t0).getUTCFullYear(), y1 = new Date(t1).getUTCFullYear();
  const span = y1 - y0;
  if (span >= 2) {
    const step = span > 6 ? 2 : 1;
    const out = [];
    for (let y = y0 + 1; y <= y1; y += step) out.push(Date.UTC(y, 0, 1));
    return out;
  }
  const out = [];
  const d = new Date(t0);
  d.setUTCDate(1);
  for (let i = 0; i < 14; i++) {
    d.setUTCMonth(d.getUTCMonth() + 1);
    if (+d > t1) break;
    if (i % 2 === 0) out.push(+d);
  }
  return out;
}

// bars: counts per bin, plus an optional overlay curve with the same bins
function histogram(el, { lo, width, counts, overlay, xFmt, tooltip }) {
  el.replaceChildren();
  const W = el.clientWidth || 500, H = el.clientHeight || 210;
  const m = { t: 10, r: 10, b: 24, l: 36 };
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}` }, el);
  const n = counts.length;
  const ymax = Math.max(...counts, ...(overlay || [])) * 1.05;
  const bw = (W - m.l - m.r) / n;
  const Y = (v) => H - m.b - (v / ymax) * (H - m.t - m.b);
  for (const t of niceTicks(0, ymax, 4)) {
    svgEl("line", { x1: m.l, x2: W - m.r, y1: Y(t), y2: Y(t), stroke: "#ece8de" }, svg);
    svgEl("text", { x: m.l - 6, y: Y(t) + 4, "text-anchor": "end" }, svg).textContent = t;
  }
  counts.forEach((c, i) => {
    const x = m.l + i * bw;
    const r = svgEl("rect", { x: x + 1, y: Y(c), width: Math.max(bw - 2, 1), height: H - m.b - Y(c), fill: "#257de0", rx: 2 }, svg);
    const hit = svgEl("rect", { x, y: m.t, width: bw, height: H - m.t - m.b, fill: "transparent" }, svg);
    hit.addEventListener("mousemove", (ev) => { r.setAttribute("fill", "#1757ac"); Tip.show(tooltip(i), ev); });
    hit.addEventListener("mouseleave", () => { r.setAttribute("fill", "#257de0"); Tip.hide(); });
  });
  if (overlay) {
    const d = overlay.map((v, i) => `${i ? "L" : "M"}${m.l + (i + 0.5) * bw},${Y(v)}`).join("");
    svgEl("path", { d, fill: "none", stroke: "#1c1b19", "stroke-width": 1.5, "stroke-dasharray": "3 3", "pointer-events": "none" }, svg);
  }
  for (const i of [0, Math.floor(n / 4), Math.floor(n / 2), Math.floor((3 * n) / 4), n - 1]) {
    svgEl("text", { x: m.l + (i + 0.5) * bw, y: H - 6, "text-anchor": "middle" }, svg).textContent = xFmt(lo + (i + 0.5) * width);
  }
}
