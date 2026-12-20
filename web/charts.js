/*
 * Small-multiple line charts for OBD-II telemetry. No dependencies.
 *
 *   const charts = new TelemetryCharts(container, { readout: "latest" });
 *   charts.update({ times: [ms...], series: [{name, label, unit, digits, values}], refs: {NAME: [{value, label}]} });
 *
 * One chart per series, all on the same time axis. Hovering (or arrow keys on a
 * focused chart) moves one crosshair across every chart, and each chart's header
 * shows its value at that moment.
 */
(function (global) {
  "use strict";

  const SVG_NS = "http://www.w3.org/2000/svg";
  const HEIGHT = 136;
  const M = { top: 12, right: 12, bottom: 22, left: 46 };
  const TIME_STEPS_S = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200];

  function svgEl(tag, attrs, parent) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const key in attrs) node.setAttribute(key, attrs[key]);
    if (parent) parent.appendChild(node);
    return node;
  }

  function niceStep(span, count) {
    if (!(span > 0)) return 1;
    const raw = span / Math.max(1, count);
    const mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const norm = raw / mag;
    return (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
  }

  function formatNumber(value, digits) {
    if (value === null || value === undefined || Number.isNaN(value)) return "–";
    return value.toLocaleString("en-CA", { minimumFractionDigits: digits, maximumFractionDigits: digits })
      .replace("-", "−");
  }

  function formatTime(ms, withSeconds) {
    const d = new Date(ms);
    const pad = (n) => String(n).padStart(2, "0");
    return pad(d.getHours()) + ":" + pad(d.getMinutes()) + (withSeconds ? ":" + pad(d.getSeconds()) : "");
  }

  function nearestIndex(times, t) {
    let lo = 0;
    let hi = times.length - 1;
    if (hi < 0) return -1;
    while (hi - lo > 1) {
      const mid = (lo + hi) >> 1;
      if (times[mid] < t) lo = mid; else hi = mid;
    }
    return Math.abs(times[lo] - t) <= Math.abs(times[hi] - t) ? lo : hi;
  }

  function gapLimit(times) {
    if (times.length < 3) return Infinity;
    const steps = [];
    for (let i = 1; i < times.length; i += Math.max(1, Math.floor(times.length / 200))) {
      steps.push(times[i] - times[i - 1]);
    }
    steps.sort((a, b) => a - b);
    return Math.max(5000, steps[steps.length >> 1] * 5);
  }

  class Chart {
    constructor(owner, meta) {
      this.owner = owner;
      this.meta = meta;
      this.card = document.createElement("section");
      this.card.className = "card chart-card";
      const header = document.createElement("header");
      this.title = document.createElement("h3");
      this.readout = document.createElement("output");
      header.append(this.title, this.readout);
      this.svg = svgEl("svg", { role: "img", tabindex: "0" });
      this.card.append(header, this.svg);
      this.width = 0;
      this.bindEvents();
    }

    bindEvents() {
      const move = (event) => {
        const box = this.svg.getBoundingClientRect();
        if (!box.width || !this.scale) return;
        const x = (event.clientX - box.left) * (this.width / box.width);
        this.owner.setHover(this.scale.timeAt(x));
      };
      this.svg.addEventListener("pointermove", move);
      this.svg.addEventListener("pointerdown", move);
      this.svg.addEventListener("pointerleave", () => this.owner.setHover(null));
      this.svg.addEventListener("blur", () => this.owner.setHover(null));
      this.svg.addEventListener("keydown", (event) => this.owner.onKey(event));
    }

    render(data, values) {
      const { meta } = this;
      this.title.textContent = meta.label;
      this.title.title = meta.name;
      this.values = values;
      const width = Math.max(240, Math.round(this.card.clientWidth - 24)) || 320;
      this.width = width;
      const svg = this.svg;
      svg.setAttribute("viewBox", `0 0 ${width} ${HEIGHT}`);
      svg.replaceChildren();

      const times = data.times;
      const refs = (data.refs && data.refs[meta.name]) || [];
      const present = values.filter((v) => v !== null && v !== undefined);
      const plotW = width - M.left - M.right;
      const plotH = HEIGHT - M.top - M.bottom;

      if (!present.length || times.length === 0) {
        this.scale = null;
        svgEl("text", { x: M.left, y: M.top + plotH / 2, class: "empty" }, svg).textContent = "No data yet";
        svg.setAttribute("aria-label", `${meta.label}: no data`);
        this.showReadout(null);
        return;
      }

      let lo = Math.min(...present, ...refs.map((r) => r.value));
      let hi = Math.max(...present, ...refs.map((r) => r.value));
      if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
      const step = niceStep(hi - lo, 3);
      lo = Math.floor(lo / step) * step;
      hi = Math.ceil(hi / step) * step;

      const t0 = times[0];
      const t1 = times[times.length - 1] > t0 ? times[times.length - 1] : t0 + 1000;
      const x = (t) => M.left + ((t - t0) / (t1 - t0)) * plotW;
      const y = (v) => M.top + (1 - (v - lo) / (hi - lo)) * plotH;
      this.scale = {
        x, y,
        timeAt: (px) => t0 + ((px - M.left) / plotW) * (t1 - t0),
      };

      // Grid and y ticks
      const digits = step >= 1 ? 0 : Math.min(3, Math.ceil(-Math.log10(step)));
      for (let v = lo; v <= hi + step / 2; v += step) {
        const yy = Math.round(y(v)) + 0.5;
        svgEl("line", { x1: M.left, x2: width - M.right, y1: yy, y2: yy,
          class: Math.abs(v - lo) < step / 2 ? "baseline" : "gridline" }, svg);
        svgEl("text", { x: M.left - 6, y: yy + 4, "text-anchor": "end", class: "tick" }, svg)
          .textContent = formatNumber(v, digits);
      }

      // Time ticks
      const spanS = (t1 - t0) / 1000;
      const maxTicks = Math.max(2, Math.floor(plotW / 80));
      const stepS = TIME_STEPS_S.find((s) => spanS / s <= maxTicks) || 14400;
      const stepMs = stepS * 1000;
      for (let t = Math.ceil(t0 / stepMs) * stepMs; t <= t1; t += stepMs) {
        svgEl("text", { x: x(t), y: HEIGHT - 6, "text-anchor": "middle", class: "tick" }, svg)
          .textContent = formatTime(t, stepS < 60);
      }

      // Reference lines: dashed, secondary ink, named at the right end
      for (const ref of refs) {
        const yy = y(ref.value);
        svgEl("line", { x1: M.left, x2: width - M.right, y1: yy, y2: yy, class: "ref" }, svg);
        const above = yy - M.top > 14;
        svgEl("text", { x: width - M.right, y: above ? yy - 4 : yy + 12, "text-anchor": "end", class: "ref-label" }, svg)
          .textContent = ref.label;
      }

      // Data line, broken at gaps (Bluetooth drops)
      const limit = gapLimit(times);
      let d = "";
      let open = false;
      for (let i = 0; i < times.length; i++) {
        const v = values[i];
        if (v === null || v === undefined || (i > 0 && times[i] - times[i - 1] > limit)) {
          open = false;
          if (v === null || v === undefined) continue;
        }
        d += (open ? "L" : "M") + x(times[i]).toFixed(1) + " " + y(v).toFixed(1);
        open = true;
      }
      svgEl("path", { d, class: "line" }, svg);

      if (this.owner.options.endDot) {
        for (let i = times.length - 1; i >= 0; i--) {
          if (values[i] !== null && values[i] !== undefined) {
            svgEl("circle", { cx: x(times[i]), cy: y(values[i]), r: 4, class: "dot" }, svg);
            break;
          }
        }
      }

      this.hoverLine = svgEl("line", { y1: M.top, y2: M.top + plotH, class: "crosshair", visibility: "hidden" }, svg);
      this.hoverDot = svgEl("circle", { r: 4, class: "dot", visibility: "hidden" }, svg);

      const min = Math.min(...present);
      const max = Math.max(...present);
      svg.setAttribute("aria-label",
        `${meta.label}, ${present.length} samples from ${formatTime(t0)} to ${formatTime(t1)}, ` +
        `between ${formatNumber(min, meta.digits)} and ${formatNumber(max, meta.digits)} ${meta.unit}`);
      this.showHover(this.owner.hoverIndex);
    }

    showHover(index) {
      if (!this.scale) return;
      const v = index === null ? null : this.values[index];
      if (index === null || v === null || v === undefined) {
        this.hoverLine.setAttribute("visibility", "hidden");
        this.hoverDot.setAttribute("visibility", "hidden");
        if (index === null) this.showReadout(null);
        else this.setReadout(null, this.owner.data.times[index]);
        return;
      }
      const t = this.owner.data.times[index];
      const xx = Math.round(this.scale.x(t)) + 0.5;
      this.hoverLine.setAttribute("x1", xx);
      this.hoverLine.setAttribute("x2", xx);
      this.hoverLine.setAttribute("visibility", "visible");
      this.hoverDot.setAttribute("cx", xx);
      this.hoverDot.setAttribute("cy", this.scale.y(v));
      this.hoverDot.setAttribute("visibility", "visible");
      this.setReadout(v, t);
    }

    showReadout() {
      const values = this.values || [];
      if (this.owner.options.readout === "mean") {
        const present = values.filter((v) => v !== null && v !== undefined);
        const mean = present.length ? present.reduce((a, b) => a + b, 0) / present.length : null;
        this.setReadout(mean, null, "mean");
      } else {
        let latest = null;
        for (let i = values.length - 1; i >= 0; i--) {
          if (values[i] !== null && values[i] !== undefined) { latest = values[i]; break; }
        }
        this.setReadout(latest, null);
      }
    }

    setReadout(value, time, note) {
      const strong = document.createElement("span");
      strong.textContent = formatNumber(value, this.meta.digits);
      const unit = document.createElement("span");
      unit.className = "unit";
      unit.textContent = this.meta.unit;
      const parts = [strong, unit];
      if (time !== null && time !== undefined) {
        const when = document.createElement("time");
        when.textContent = formatTime(time, true);
        parts.push(when);
      } else if (note) {
        const label = document.createElement("time");
        label.textContent = note;
        parts.push(label);
      }
      this.readout.replaceChildren(...parts);
    }
  }

  class TelemetryCharts {
    constructor(container, options) {
      this.container = container;
      this.options = Object.assign({ readout: "latest", endDot: false }, options || {});
      this.charts = new Map();
      this.data = { times: [], series: [], refs: {} };
      this.hoverIndex = null;
      this.hoverTime = null;
      if (global.ResizeObserver) {
        let last = 0;
        new ResizeObserver(() => {
          const w = container.clientWidth;
          if (w !== last) { last = w; this.renderAll(); }
        }).observe(container);
      }
    }

    update(data) {
      this.data = data;
      const keep = new Set(data.series.map((s) => s.name));
      for (const [name, chart] of this.charts) {
        if (!keep.has(name)) { chart.card.remove(); this.charts.delete(name); }
      }
      for (const meta of data.series) {
        if (!this.charts.has(meta.name)) {
          const chart = new Chart(this, meta);
          this.charts.set(meta.name, chart);
          this.container.appendChild(chart.card);
        }
        this.charts.get(meta.name).meta = meta;
      }
      this.hoverIndex = this.hoverTime === null ? null : nearestIndex(data.times, this.hoverTime);
      if (this.hoverIndex === -1) this.hoverIndex = null;
      this.renderAll();
    }

    renderAll() {
      for (const meta of this.data.series) {
        const chart = this.charts.get(meta.name);
        if (chart) chart.render(this.data, meta.values);
      }
    }

    setHover(time) {
      this.hoverTime = time;
      const index = time === null ? -1 : nearestIndex(this.data.times, time);
      this.hoverIndex = index === -1 ? null : index;
      for (const chart of this.charts.values()) chart.showHover(this.hoverIndex);
    }

    onKey(event) {
      const n = this.data.times.length;
      if (!n) return;
      let index = this.hoverIndex === null ? n - 1 : this.hoverIndex;
      const jump = Math.max(1, Math.round(n / 50));
      if (event.key === "ArrowLeft") index -= event.shiftKey ? jump : 1;
      else if (event.key === "ArrowRight") index += event.shiftKey ? jump : 1;
      else if (event.key === "Home") index = 0;
      else if (event.key === "End") index = n - 1;
      else if (event.key === "Escape") { this.setHover(null); return; }
      else return;
      event.preventDefault();
      index = Math.max(0, Math.min(n - 1, index));
      this.setHover(this.data.times[index]);
    }
  }

  TelemetryCharts.formatNumber = formatNumber;
  TelemetryCharts.formatTime = formatTime;
  global.TelemetryCharts = TelemetryCharts;
})(window);
