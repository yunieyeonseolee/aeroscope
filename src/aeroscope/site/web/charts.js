/* AeroScope chart kit: dependency-free SVG charts (bars, lines, histogram, segmented bar, diverging).
   Marks: thin bars with 4px rounded data-ends, 2px lines, hairline grid; hover tooltips; colours via CSS tokens. */
(function (global) {
  const NS = "http://www.w3.org/2000/svg";
  const cssv = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
  const fmtInt = v => Math.round(v).toLocaleString("en-US");
  function el(tag, attrs = {}, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  let tt;
  function tip(html, ev) {
    if (!tt) { tt = document.createElement("div"); tt.id = "tt"; tt.setAttribute("role", "tooltip"); document.body.appendChild(tt); }
    tt.innerHTML = html; tt.style.opacity = 1;
    const pad = 14, w = tt.offsetWidth, h = tt.offsetHeight;
    let x = ev.clientX + pad, y = ev.clientY + pad;
    if (x + w > innerWidth - 8) x = ev.clientX - w - pad;
    if (y + h > innerHeight - 8) y = ev.clientY - h - pad;
    tt.style.left = x + "px"; tt.style.top = y + "px";
  }
  const hide = () => { if (tt) tt.style.opacity = 0; };
  function niceStep(v) { const p = Math.pow(10, Math.floor(Math.log10(v || 1))), f = v / p; return (f <= 1 ? 1 : f <= 2 ? 2 : f <= 2.5 ? 2.5 : f <= 5 ? 5 : 10) * p; }
  function scale(v, n = 4) { const step = niceStep((v || 1) / n); return { max: Math.ceil(v / step - 1e-9) * step || step, step }; }
  function ticks(max, n = 4) { const s = scale(max, n).step, out = []; for (let t = 0; t <= max + 1e-9; t += s) out.push(+t.toFixed(10)); return out; }
  function text(p, x, y, s, a = {}) { const t = el("text", { x, y, fill: cssv("--ink-2"), "font-size": 12, ...a }, p); t.textContent = s; return t; }
  function svgIn(c, H) {
    c.innerHTML = "";
    const W = Math.max(260, c.clientWidth || 600);
    const svg = el("svg", { viewBox: `0 0 ${W} ${H}`, width: W, height: H, role: "img" }, c);
    return [svg, W];
  }
  function bar(p, x, y, w, h, color, horizontal) {
    if (!(w > 0) || !(h > 0)) return;
    const r = Math.min(4, horizontal ? w : h, horizontal ? h / 2 : w / 2);
    const d = horizontal
      ? `M${x},${y} h${w - r} a${r},${r} 0 0 1 ${r},${r} v${h - 2 * r} a${r},${r} 0 0 1 ${-r},${r} h${-(w - r)} z`
      : `M${x},${y + h} v${-(h - r)} a${r},${r} 0 0 1 ${r},${-r} h${w - 2 * r} a${r},${r} 0 0 1 ${r},${r} v${h - r} z`;
    el("path", { d, fill: color }, p);
  }
  function hit(p, x, y, w, h, html) {
    const r = el("rect", { x, y, width: w, height: h, fill: "transparent" }, p);
    r.addEventListener("mousemove", ev => tip(typeof html === "function" ? html() : html, ev)); r.addEventListener("mouseleave", hide);
    return r;
  }
  const empty = (c, msg) => { c.innerHTML = `<div class="empty">${msg || "No flights match these filters."}</div>`; };

  /* Horizontal ranked bars. */
  function hbar(c, rows, o) {
    if (!rows.length) return empty(c);
    const rowH = 24, top = 4, bottom = 22;
    const [svg, W] = svgIn(c, top + rows.length * rowH + bottom);
    const x0 = Math.min(o.labelW || 120, W * 0.42), x1 = W - (o.endLabel ? 46 : 12);
    const max = scale(Math.max(...rows.map(o.value))).max, sx = v => x0 + (v / max) * (x1 - x0);
    for (const t of ticks(max)) {
      el("line", { x1: sx(t), x2: sx(t), y1: top, y2: top + rows.length * rowH, stroke: cssv("--grid") }, svg);
      text(svg, sx(t), top + rows.length * rowH + 16, o.tick ? o.tick(t) : fmtInt(t), { "text-anchor": "middle", fill: cssv("--muted") });
    }
    rows.forEach((r, i) => {
      const y = top + i * rowH, lab = o.label(r), maxCh = Math.floor((x0 - 10) / 6.6);
      text(svg, x0 - 8, y + rowH / 2 + 4, lab.length > maxCh ? lab.slice(0, maxCh - 1) + "…" : lab, { "text-anchor": "end", fill: cssv("--ink") });
      bar(svg, x0, y + 5, sx(o.value(r)) - x0, rowH - 10, o.color ? o.color(r) : cssv("--s1"), true);
      if (o.endLabel) text(svg, sx(o.value(r)) + 6, y + rowH / 2 + 4, o.endLabel(r), {});
      hit(svg, 0, y, W, rowH, () => o.tip(r));
    });
    el("line", { x1: x0, x2: x0, y1: top, y2: top + rows.length * rowH, stroke: cssv("--axis") }, svg);
  }

  /* Vertical bars (also used as a histogram). */
  function vbar(c, rows, o) {
    if (!rows.length || !rows.some(r => o.value(r) > 0)) return empty(c);
    const H = o.height || 210, left = 48, bottom = 24, top = 8;
    const [svg, W] = svgIn(c, H);
    const max = scale(Math.max(...rows.map(o.value))).max, plotH = H - top - bottom, sy = v => top + plotH - (v / max) * plotH;
    for (const t of ticks(max)) {
      el("line", { x1: left, x2: W - 4, y1: sy(t), y2: sy(t), stroke: cssv("--grid") }, svg);
      text(svg, left - 6, sy(t) + 4, o.ytick ? o.ytick(t) : fmtInt(t), { "text-anchor": "end", fill: cssv("--muted") });
    }
    const step = (W - left - 4) / rows.length, gap = o.gap === undefined ? 2 : o.gap, bw = Math.max(1, Math.min(step - gap, o.maxBar || 36));
    const every = Math.ceil(rows.length / Math.max(1, Math.floor((W - left) / (o.labelEvery || 34))));
    rows.forEach((r, i) => {
      const x = left + i * step + (step - bw) / 2, v = o.value(r);
      bar(svg, x, sy(v), bw, top + plotH - sy(v), o.color ? o.color(r) : cssv("--s1"), false);
      if (i % every === 0) text(svg, left + i * step + step / 2, H - 6, o.label(r), { "text-anchor": "middle", fill: cssv("--muted") });
      hit(svg, left + i * step, top, step, plotH, () => o.tip(r));
    });
    el("line", { x1: left, x2: W - 4, y1: top + plotH, y2: top + plotH, stroke: cssv("--axis") }, svg);
  }

  /* Lines with crosshair; values may contain null (gaps). */
  function lines(c, labels, series, o) {
    const all = series.flatMap(s => s.values).filter(v => v !== null && v !== undefined && !isNaN(v));
    if (!all.length) return empty(c);
    const H = o.height || 220, left = 54, right = o.right || 84, bottom = 24, top = 10;
    const [svg, W] = svgIn(c, H);
    let lo = o.zero ? 0 : Math.min(...all), hi = Math.max(...all); const pad = (hi - lo) * 0.12 || Math.max(1, hi * 0.05);
    if (!o.zero) lo -= pad; hi += pad;
    const plotH = H - top - bottom, plotW = W - left - right;
    const sx = i => left + (labels.length === 1 ? plotW / 2 : (i / (labels.length - 1)) * plotW);
    const sy = v => top + plotH - ((v - lo) / (hi - lo)) * plotH;
    const st = niceStep((hi - lo) / 4);
    for (let t = Math.ceil(lo / st) * st; t <= hi; t += st) {
      el("line", { x1: left, x2: left + plotW, y1: sy(t), y2: sy(t), stroke: cssv("--grid") }, svg);
      text(svg, left - 6, sy(t) + 4, o.tick ? o.tick(t) : fmtInt(t), { "text-anchor": "end", fill: cssv("--muted") });
    }
    const every = Math.ceil(labels.length / Math.max(1, Math.floor(plotW / 46)));
    labels.forEach((l, i) => { if (i % every === 0) text(svg, sx(i), H - 6, l, { "text-anchor": "middle", fill: cssv("--muted") }); });
    for (const s of series) {
      let d = "", pen = false;
      s.values.forEach((v, i) => { if (v === null || v === undefined || isNaN(v)) { pen = false; return; } d += (pen ? "L" : "M") + sx(i) + "," + sy(v); pen = true; });
      el("path", { d, fill: "none", stroke: s.color, "stroke-width": 2, "stroke-linejoin": "round", "stroke-dasharray": s.dash || "" }, svg);
      if (s.values.length === 1) el("circle", { cx: sx(0), cy: sy(s.values[0]), r: 4, fill: s.color }, svg);
      const li = s.values.map((v, i) => [v, i]).filter(([v]) => v !== null && !isNaN(v)).pop();
      if (li && s.name) text(svg, sx(li[1]) + 8, sy(li[0]) + 4, s.name, {});
    }
    const cross = el("line", { y1: top, y2: top + plotH, stroke: cssv("--axis"), opacity: 0 }, svg);
    const dots = series.map(s => el("circle", { r: 4.5, fill: s.color, stroke: cssv("--surface"), "stroke-width": 2, opacity: 0 }, svg));
    const h = el("rect", { x: left, y: top, width: plotW, height: plotH, fill: "transparent" }, svg);
    h.addEventListener("mousemove", ev => {
      const r = svg.getBoundingClientRect(), px = (ev.clientX - r.left) * (W / r.width);
      const i = Math.max(0, Math.min(labels.length - 1, Math.round(((px - left) / (plotW || 1)) * (labels.length - 1))));
      cross.setAttribute("x1", sx(i)); cross.setAttribute("x2", sx(i)); cross.setAttribute("opacity", 1);
      series.forEach((s, k) => { const v = s.values[i]; const ok = v !== null && v !== undefined && !isNaN(v); dots[k].setAttribute("opacity", ok ? 1 : 0); if (ok) { dots[k].setAttribute("cx", sx(i)); dots[k].setAttribute("cy", sy(v)); } });
      tip(`<b>${o.tipLabel ? o.tipLabel(i) : labels[i]}</b><br>` + series.map(s => `${s.long || s.name}: ${s.values[i] === null || s.values[i] === undefined ? "–" : o.fmt(s.values[i])}`).join("<br>"), ev);
    });
    h.addEventListener("mouseleave", () => { cross.setAttribute("opacity", 0); dots.forEach(d => d.setAttribute("opacity", 0)); hide(); });
  }

  /* Tall segmented bar with in-segment labels. */
  function segbar(c, parts, o = {}) {
    const total = parts.reduce((a, p) => a + p.value, 0);
    if (!(total > 0)) return empty(c);
    const [svg, W] = svgIn(c, 62);
    let x = 0;
    parts.forEach((p, i) => {
      const w = (p.value / total) * W - (i < parts.length - 1 ? 2 : 0);
      el("rect", { x, y: 0, width: Math.max(0, w), height: 40, rx: 4, fill: p.color }, svg);
      const lab = `${p.name} ${Math.round(100 * p.value / total)}%`;
      if (w > lab.length * 7 + 12) text(svg, x + 10, 25, lab, { fill: "#ffffff", "font-weight": 600 });
      else text(svg, x + 2, 56, lab, {});
      hit(svg, x, 0, w, 40, () => o.tip ? o.tip(p, total) : `<b>${p.name}</b><br>${Math.round(100 * p.value / total)}%`);
      x += w + 2;
    });
  }

  /* Grouped vertical bars (2-3 series). */
  function groupbar(c, cats, series, o) {
    const H = o.height || 210, left = 44, bottom = 24, top = 8;
    const [svg, W] = svgIn(c, H);
    const max = scale(Math.max(...series.flatMap(s => s.values))).max, plotH = H - top - bottom, sy = v => top + plotH - (v / max) * plotH;
    for (const t of ticks(max)) { el("line", { x1: left, x2: W - 4, y1: sy(t), y2: sy(t), stroke: cssv("--grid") }, svg); text(svg, left - 6, sy(t) + 4, fmtInt(t), { "text-anchor": "end", fill: cssv("--muted") }); }
    const step = (W - left - 4) / cats.length, bw = Math.min(26, (step - 14) / series.length);
    cats.forEach((cat, i) => {
      const gx = left + i * step + (step - bw * series.length - 2 * (series.length - 1)) / 2;
      series.forEach((s, k) => bar(svg, gx + k * (bw + 2), sy(s.values[i]), bw, top + plotH - sy(s.values[i]), s.color, false));
      text(svg, left + i * step + step / 2, H - 6, cat, { "text-anchor": "middle", fill: cssv("--muted") });
      hit(svg, left + i * step, top, step, plotH, () => `<b>${cat}</b><br>` + series.map(s => `${s.name}: ${o.fmt(s.values[i])}`).join("<br>"));
    });
    el("line", { x1: left, x2: W - 4, y1: top + plotH, y2: top + plotH, stroke: cssv("--axis") }, svg);
  }

  /* Table twin for any chart. */
  function table(details, cols, rows) {
    details.innerHTML = "<summary>Show table</summary>";
    const wrap = document.createElement("div"); wrap.className = "tablewrap";
    wrap.innerHTML = "<table><thead><tr>" + cols.map(c => `<th class="${c.n ? "n" : ""}">${c.h}</th>`).join("") + "</tr></thead><tbody>" +
      rows.map(r => "<tr>" + cols.map(c => `<td class="${c.n ? "n" : ""}">${c.f(r)}</td>`).join("") + "</tr>").join("") + "</tbody></table>";
    details.appendChild(wrap);
  }

  global.Charts = { hbar, vbar, lines, segbar, groupbar, table, tip, hide, cssv, fmtInt, scale };
})(window);
