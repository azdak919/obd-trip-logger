/*
 * Small-multiple line charts for OBD-II telemetry, drawn with uPlot (MIT,
 * web/vendor/uplot). Load uPlot before this file.
 *
 *   const charts = new TelemetryCharts(container, { readout: "latest", endDot: true });
 *   charts.update({ times: [ms...], series: [{name, label, unit, digits, values}], refs: {NAME: [{value, label}]} });
 *
 * One chart per series on a shared time axis. Hovering moves one cursor across
 * every chart and each header shows its value at that moment. Drag across a
 * chart to zoom all of them; double-click to zoom back out. A focused chart
 * also takes the arrow keys (Shift for bigger steps), Home, End and Escape.
 */
(function (global) {
  "use strict";

  const HEIGHT = 150;
  let instances = 0;

  function cssVar(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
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

  function present(v) {
    return v !== null && v !== undefined;
  }

  /* Shared x in seconds, with a null point slipped into every gap (Bluetooth drop) so lines break there. */
  function withGaps(times) {
    const steps = [];
    for (let i = 1; i < times.length; i += Math.max(1, Math.floor(times.length / 200))) steps.push(times[i] - times[i - 1]);
    steps.sort((a, b) => a - b);
    const limit = steps.length ? Math.max(5000, steps[steps.length >> 1] * 5) : Infinity;
    const x = [];
    const source = [];
    for (let i = 0; i < times.length; i++) {
      if (i > 0 && times[i] - times[i - 1] > limit) {
        x.push((times[i - 1] + 1) / 1000);
        source.push(-1);
      }
      x.push(times[i] / 1000);
      source.push(i);
    }
    return { x, source };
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
      this.plot = document.createElement("div");
      this.plot.className = "plot";
      this.plot.tabIndex = 0;
      this.plot.setAttribute("role", "img");
      this.card.append(header, this.plot);
      this.plot.addEventListener("keydown", (event) => this.onKey(event));
      this.u = null;
      this.y = [];
      this.step = 1;
    }

    width() {
      return Math.max(240, Math.round(this.card.clientWidth - 24)) || 320;
    }

    yRange(min, max) {
      const refs = (this.owner.data.refs && this.owner.data.refs[this.meta.name]) || [];
      let lo = min;
      let hi = max;
      for (const r of refs) { lo = lo === null ? r.value : Math.min(lo, r.value); hi = hi === null ? r.value : Math.max(hi, r.value); }
      if (lo === null || hi === null) return [0, 1];
      if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
      this.step = niceStep(hi - lo, 3);
      return [Math.floor(lo / this.step) * this.step, Math.ceil(hi / this.step) * this.step];
    }

    options() {
      const ink = cssVar("--text-secondary");
      const grid = cssVar("--grid");
      const line = cssVar("--series-1");
      const surface = cssVar("--surface-1");
      const font = "11px system-ui, -apple-system, 'Segoe UI', sans-serif";
      const self = this;
      return {
        width: this.width(),
        height: HEIGHT,
        legend: { show: false },
        padding: [10, 12, 0, 0],
        cursor: {
          sync: { key: this.owner.syncKey, setSeries: false },
          drag: { x: true, y: false, setScale: true },
          y: false,
          points: { size: 9, width: 2, stroke: surface, fill: line },
        },
        scales: {
          x: { time: true },
          y: { range: (u, min, max) => self.yRange(min, max) },
        },
        axes: [
          {
            stroke: ink, font, size: 26, gap: 4, space: 70,
            incrs: [1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 14400],
            grid: { show: false },
            ticks: { show: false },
            values: (u, splits, axisIdx, space, incr) => splits.map((s) => formatTime(s * 1000, incr < 60)),
          },
          {
            stroke: ink, font, size: 48, gap: 6,
            grid: { stroke: grid, width: 1 },
            ticks: { show: false },
            splits: (u) => {
              const [lo, hi] = [u.scales.y.min, u.scales.y.max];
              const out = [];
              for (let v = lo; v <= hi + self.step / 2; v += self.step) out.push(v);
              return out;
            },
            values: (u, splits) => {
              const digits = self.step >= 1 ? 0 : Math.min(3, Math.ceil(-Math.log10(self.step)));
              return splits.map((v) => formatNumber(v, digits));
            },
          },
        ],
        series: [
          {},
          { stroke: line, width: 2, spanGaps: false, points: { show: false } },
        ],
        hooks: {
          drawAxes: [(u) => self.drawRefs(u, ink)],
          draw: [(u) => self.drawEndDot(u, line, surface)],
          setCursor: [(u) => self.showReadout(u.cursor.idx)],
          setSelect: [(u) => { if (u.select.width > 0) self.owner.userZoomed = true; }],
          setScale: [(u, key) => { if (key === "x") self.owner.syncZoom(self, u.scales.x.min, u.scales.x.max); }],
        },
      };
    }

    drawRefs(u, ink) {
      const refs = (this.owner.data.refs && this.owner.data.refs[this.meta.name]) || [];
      if (!refs.length) return;
      const ctx = u.ctx;
      const dpr = devicePixelRatio || 1;
      const { left, top, width, height } = u.bbox;
      ctx.save();
      ctx.strokeStyle = ink;
      ctx.fillStyle = ink;
      ctx.lineWidth = 1.5 * dpr;
      ctx.setLineDash([6 * dpr, 4 * dpr]);
      ctx.font = `${11 * dpr}px system-ui, -apple-system, 'Segoe UI', sans-serif`;
      ctx.textAlign = "right";
      for (const ref of refs) {
        const y = Math.round(u.valToPos(ref.value, "y", true)) + 0.5;
        if (y < top - 1 || y > top + height + 1) continue;
        ctx.beginPath();
        ctx.moveTo(left, y);
        ctx.lineTo(left + width, y);
        ctx.stroke();
        ctx.fillText(ref.label, left + width, y - top > 16 * dpr ? y - 4 * dpr : y + 13 * dpr);
      }
      ctx.restore();
    }

    drawEndDot(u, line, surface) {
      if (!this.owner.options.endDot) return;
      const xs = u.data[0];
      const ys = u.data[1];
      for (let i = ys.length - 1; i >= 0; i--) {
        if (!present(ys[i])) continue;
        if (xs[i] < u.scales.x.min || xs[i] > u.scales.x.max) return;
        const dpr = devicePixelRatio || 1;
        const ctx = u.ctx;
        ctx.save();
        ctx.beginPath();
        ctx.arc(u.valToPos(xs[i], "x", true), u.valToPos(ys[i], "y", true), 4 * dpr, 0, 2 * Math.PI);
        ctx.fillStyle = line;
        ctx.strokeStyle = surface;
        ctx.lineWidth = 2 * dpr;
        ctx.fill();
        ctx.stroke();
        ctx.restore();
        return;
      }
    }

    setData(x, y, resetScales) {
      this.y = y;
      this.title.textContent = this.meta.label;
      this.title.title = this.meta.name;
      const values = y.filter(present);
      if (!values.length) {
        this.destroy();
        this.plot.textContent = "No data yet";
        this.plot.classList.add("empty");
        this.plot.setAttribute("aria-label", `${this.meta.label}: no data`);
        this.showReadout(null);
        return;
      }
      if (!this.u) {
        this.plot.textContent = "";
        this.plot.classList.remove("empty");
        this.u = new uPlot(this.options(), [x, y], this.plot);
      } else {
        this.u.setData([x, y], resetScales);
        // Keep the reading under a still pointer when live data arrives.
        const { left, top } = this.u.cursor;
        if (left >= 0) this.u.setCursor({ left, top });
      }
      const min = Math.min(...values);
      const max = Math.max(...values);
      this.plot.setAttribute("aria-label",
        `${this.meta.label}, ${values.length} samples from ${formatTime(x[0] * 1000)} to ${formatTime(x[x.length - 1] * 1000)}, ` +
        `between ${formatNumber(min, this.meta.digits)} and ${formatNumber(max, this.meta.digits)} ${this.meta.unit}`);
      this.showReadout(this.u.cursor.idx);
    }

    showReadout(idx) {
      const strong = document.createElement("span");
      const unit = document.createElement("span");
      unit.className = "unit";
      unit.textContent = this.meta.unit;
      const parts = [strong, unit];
      const note = document.createElement("time");
      if (idx !== null && idx !== undefined && this.u) {
        strong.textContent = formatNumber(this.y[idx], this.meta.digits);
        note.textContent = formatTime(this.u.data[0][idx] * 1000, true);
        parts.push(note);
      } else if (this.owner.options.readout === "mean") {
        const values = this.y.filter(present);
        strong.textContent = formatNumber(values.length ? values.reduce((a, b) => a + b, 0) / values.length : null, this.meta.digits);
        note.textContent = "mean";
        parts.push(note);
      } else {
        let latest = null;
        for (let i = this.y.length - 1; i >= 0; i--) if (present(this.y[i])) { latest = this.y[i]; break; }
        strong.textContent = formatNumber(latest, this.meta.digits);
      }
      this.readout.replaceChildren(...parts);
    }

    onKey(event) {
      const u = this.u;
      if (!u) return;
      const n = u.data[0].length;
      let idx = u.cursor.idx === null || u.cursor.idx === undefined ? n - 1 : u.cursor.idx;
      const jump = Math.max(1, Math.round(n / 50));
      if (event.key === "ArrowLeft") idx -= event.shiftKey ? jump : 1;
      else if (event.key === "ArrowRight") idx += event.shiftKey ? jump : 1;
      else if (event.key === "Home") idx = 0;
      else if (event.key === "End") idx = n - 1;
      else if (event.key === "Escape") { u.setCursor({ left: -10, top: -10 }, true, true); return; }
      else return;
      event.preventDefault();
      idx = Math.max(0, Math.min(n - 1, idx));
      // The third argument publishes the move to the other charts, as a pointer would.
      u.setCursor({ left: u.valToPos(u.data[0][idx], "x"), top: u.bbox.height / (devicePixelRatio || 1) / 2 }, true, true);
    }

    resize() {
      if (this.u) this.u.setSize({ width: this.width(), height: HEIGHT });
    }

    destroy() {
      if (this.u) { this.u.destroy(); this.u = null; }
    }
  }

  class TelemetryCharts {
    constructor(container, options) {
      this.container = container;
      this.options = Object.assign({ readout: "latest", endDot: false }, options || {});
      this.syncKey = "fb20-" + (instances += 1);
      this.charts = new Map();
      this.data = { times: [], series: [], refs: {} };
      this.userZoomed = false;
      this.syncing = false;
      this.full = null;

      if (global.ResizeObserver) {
        let last = 0;
        new ResizeObserver(() => {
          const w = container.clientWidth;
          if (w !== last) { last = w; for (const c of this.charts.values()) c.resize(); }
        }).observe(container);
      }
      // Rebuild with the new colors when the theme changes (system setting or the page's toggle).
      matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => this.rebuild());
      new MutationObserver(() => this.rebuild())
        .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
      container.addEventListener("dblclick", () => { this.userZoomed = false; });
    }

    update(data) {
      this.data = data;
      const { x, source } = withGaps(data.times);
      this.full = x.length ? [x[0], x[x.length - 1]] : null;
      const keep = new Set(data.series.map((s) => s.name));
      for (const [name, chart] of this.charts) {
        if (!keep.has(name)) { chart.destroy(); chart.card.remove(); this.charts.delete(name); }
      }
      this.syncing = true;
      try {
        for (const meta of data.series) {
          let chart = this.charts.get(meta.name);
          if (!chart) {
            chart = new Chart(this, meta);
            this.charts.set(meta.name, chart);
            this.container.appendChild(chart.card);
          }
          chart.meta = meta;
          const y = source.map((i) => (i < 0 ? null : meta.values[i]));
          chart.setData(x, y, !this.userZoomed);
        }
      } finally {
        this.syncing = false;
      }
    }

    syncZoom(source, min, max) {
      if (this.syncing) return;
      if (this.full && min <= this.full[0] + 1e-6 && max >= this.full[1] - 1e-6) this.userZoomed = false;
      this.syncing = true;
      try {
        for (const chart of this.charts.values()) {
          if (chart !== source && chart.u) chart.u.setScale("x", { min, max });
        }
      } finally {
        this.syncing = false;
      }
    }

    rebuild() {
      for (const chart of this.charts.values()) chart.destroy();
      this.update(this.data);
    }
  }

  TelemetryCharts.formatNumber = formatNumber;
  TelemetryCharts.formatTime = formatTime;
  global.TelemetryCharts = TelemetryCharts;
})(window);
