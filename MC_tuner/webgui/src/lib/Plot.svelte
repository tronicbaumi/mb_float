<script>
  // time plot (uPlot: fast enough for the live modes); data = [x[], y1[], y2[], ...], series = [{label, color, dash?, width?}]
  import uPlot from 'uplot';
  import 'uplot/dist/uPlot.min.css';

  let { title = '', data = null, series = [], xLabel = 'Time [ms]', yLabel = '', sync = null, vline = null } = $props();

  let box;
  let plot = null;

  const axis = (label) => ({
    label, stroke: '#c8ccd2', grid: { stroke: 'rgba(255,255,255,0.08)', width: 1 },
    ticks: { stroke: 'rgba(255,255,255,0.15)', width: 1 }, labelSize: 18, size: 46,
  });

  function make(w, h) {
    const opts = {
      width: w, height: h,
      legend: { show: series.length > 1, live: false },
      cursor: sync ? { sync: { key: sync } } : {},
      scales: { x: { time: false } },
      axes: [axis(xLabel), axis(yLabel)],
      series: [{ label: 'x' }, ...series.map((s) => ({ label: s.label, stroke: s.color, width: s.width ?? 2, dash: s.dash,
                                                     points: { show: false } }))],
      hooks: {
        draw: [(u) => {
          if (vline == null) return;
          const x = u.valToPos(vline, 'x', true);
          const { ctx } = u;
          ctx.save();
          ctx.strokeStyle = '#787878';
          ctx.setLineDash([5, 4]);
          ctx.beginPath();
          ctx.moveTo(x, u.bbox.top);
          ctx.lineTo(x, u.bbox.top + u.bbox.height);
          ctx.stroke();
          ctx.restore();
        }],
      },
    };
    const empty = [[], ...series.map(() => [])];
    return new uPlot(opts, data ?? empty, box);
  }

  $effect(() => {
    xLabel; yLabel;                        // a new axis label rebuilds the plot (the turnkey trace switches A / rpm / V)
    const ro = new ResizeObserver(() => {
      const legend = series.length > 1 ? 26 : 0;
      const w = Math.max(200, box.clientWidth), h = Math.max(120, box.clientHeight - legend);
      if (!plot) plot = make(w, h);
      else plot.setSize({ width: w, height: h });
    });
    ro.observe(box);
    return () => { ro.disconnect(); plot?.destroy(); plot = null; };
  });

  $effect(() => {
    const d = data;
    if (plot && d) plot.setData(d);
  });
</script>

<div class="plot">
  <div class="title">{title}</div>
  <div class="canvas" bind:this={box}></div>
</div>

<style>
  .plot { display: flex; flex-direction: column; min-height: 0; height: 100%; background: #181a1e;
          border: 1px solid var(--border); border-radius: 3px; }
  .title { text-align: center; color: #c8ccd2; padding: 4px 0 0; font-size: 12px; }
  .canvas { flex: 1; min-height: 0; overflow: hidden; }
  .canvas :global(.u-legend) { color: #c8ccd2; font-size: 11px; }
</style>
