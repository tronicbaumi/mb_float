<script>
  // plot of the pyX2Cscope tab (uPlot): data = [x[], y1[], ...], series = [{label, color}] (a new channel set rebuilds the
  // plot), vline: the dashed trigger line, cursors: [a, b] (x values) or null - drag them with the mouse (oncursor(i, x))
  import uPlot from 'uplot';
  import 'uplot/dist/uPlot.min.css';

  let { data = null, series = [], xLabel = 'time [ms]', vline = null, cursors = null, oncursor = null, gaps = false } = $props();

  const CURSOR_COLORS = ['rgb(255,255,120)', 'rgb(120,255,255)'];
  const BG = '#181a1e';
  let box;
  let plot = null;
  // the draw hook reads these (not reactive inside uPlot)
  let cur = { vline: null, cursors: null };

  const axis = (label) => ({
    label, stroke: '#c8ccd2', grid: { stroke: 'rgba(255,255,255,0.08)', width: 1 },
    ticks: { stroke: 'rgba(255,255,255,0.15)', width: 1 }, labelSize: 18, size: 50,
  });

  function line(u, x, color, dash, label) {
    if (x == null || !Number.isFinite(x)) return;
    const px = u.valToPos(x, 'x', true);
    if (px < u.bbox.left || px > u.bbox.left + u.bbox.width) return;
    const { ctx } = u;
    ctx.save();
    ctx.strokeStyle = color;
    ctx.lineWidth = devicePixelRatio;
    if (dash) ctx.setLineDash([5 * devicePixelRatio, 4 * devicePixelRatio]);
    ctx.beginPath();
    ctx.moveTo(px, u.bbox.top);
    ctx.lineTo(px, u.bbox.top + u.bbox.height);
    ctx.stroke();
    if (label) {
      ctx.fillStyle = color;
      ctx.font = `${11 * devicePixelRatio}px Segoe UI, sans-serif`;
      ctx.fillText(label, px + 3 * devicePixelRatio, u.bbox.top + 12 * devicePixelRatio);
    }
    ctx.restore();
  }

  function make(w, h, ser) {
    const opts = {
      width: w, height: h,
      legend: { show: ser.length > 0, live: false },
      scales: { x: { time: false } },
      axes: [axis(xLabel), axis('')],
      series: [{ label: 'x' }, ...ser.map((s) => ({ label: s.label, stroke: s.color, width: 2, points: { show: false },
                                                     spanGaps: gaps }))],
      hooks: {
        draw: [(u) => {
          line(u, cur.vline, '#787878', true, '');
          if (cur.cursors) cur.cursors.forEach((x, i) => line(u, x, CURSOR_COLORS[i], false, 'AB'[i]));
        }],
      },
    };
    return new uPlot(opts, data ?? [[], ...ser.map(() => [])], box);
  }

  const seriesKey = $derived(JSON.stringify(series));
  let size = { w: 400, h: 200 };

  function legendH() { return plot?.root.querySelector('.u-legend')?.offsetHeight ?? (series.length ? 24 : 0); }

  $effect(() => {
    seriesKey; xLabel;                                   // a new channel set rebuilds the plot
    const ser = JSON.parse(seriesKey);
    const ro = new ResizeObserver(() => {
      size = { w: Math.max(200, box.clientWidth), h: Math.max(100, box.clientHeight - legendH()) };
      if (!plot) plot = make(size.w, size.h, ser);
      else plot.setSize({ width: size.w, height: size.h });
    });
    ro.observe(box);
    return () => { ro.disconnect(); plot?.destroy(); plot = null; };
  });

  $effect(() => {
    const d = data;
    seriesKey;
    if (plot) plot.setData(d ?? [[], ...series.map(() => [])]);
  });

  $effect(() => {
    cur = { vline, cursors: cursors ? [...cursors] : null };
    plot?.redraw(false, false);
  });

  // dragging a cursor (captured before uPlot's own drag-to-zoom)
  let dragging = -1;
  function near(e) {
    if (!plot || !cur.cursors) return -1;
    const r = plot.over.getBoundingClientRect();
    const x = e.clientX - r.left;
    if (e.clientY < r.top || e.clientY > r.bottom || x < 0 || x > r.width) return -1;
    let best = -1, bd = 7;
    cur.cursors.forEach((c, i) => { const d = Math.abs(plot.valToPos(c, 'x') - x); if (d < bd) { bd = d; best = i; } });
    return best;
  }
  function down(e) {
    const i = near(e);
    if (i < 0) return;
    e.stopPropagation();
    e.preventDefault();
    dragging = i;
    const move = (ev) => {
      const r = plot.over.getBoundingClientRect();
      const x = Math.min(Math.max(ev.clientX - r.left, 0), r.width);
      oncursor?.(dragging, plot.posToVal(x, 'x'));
    };
    const up = () => { dragging = -1; window.removeEventListener('mousemove', move); window.removeEventListener('mouseup', up); };
    window.addEventListener('mousemove', move);
    window.addEventListener('mouseup', up);
  }
  let hover = $state(false);
  function moveHover(e) { hover = dragging >= 0 || near(e) >= 0; }

  /** the plot as PNG (data URL): dark background, the canvas, the legend labels */
  export function png() {
    if (!plot) return '';
    const src = plot.ctx.canvas;
    const c = document.createElement('canvas');
    c.width = src.width;
    c.height = src.height;
    const ctx = c.getContext('2d');
    ctx.fillStyle = BG;
    ctx.fillRect(0, 0, c.width, c.height);
    ctx.drawImage(src, 0, 0);
    ctx.font = `${12 * devicePixelRatio}px Segoe UI, sans-serif`;
    let x = plot.bbox.left + 8 * devicePixelRatio;
    for (const s of series) {
      ctx.fillStyle = s.color;
      ctx.fillText(s.label, x, plot.bbox.top + 14 * devicePixelRatio);
      x += ctx.measureText(s.label).width + 16 * devicePixelRatio;
    }
    return c.toDataURL('image/png');
  }
</script>

<!-- svelte-ignore a11y_no_static_element_interactions -->
<div class="plot" onmousedowncapture={down} onmousemove={moveHover} class:grab={hover}>
  <div class="canvas" bind:this={box}></div>
</div>

<style>
  .plot { display: flex; flex-direction: column; min-height: 0; height: 100%; background: #181a1e;
          border: 1px solid var(--border); border-radius: 3px; }
  .canvas { flex: 1; min-height: 0; overflow: hidden; }
  .canvas :global(.u-legend) { color: #c8ccd2; font-size: 11px; }
  .grab :global(.u-over) { cursor: ew-resize; }
</style>
