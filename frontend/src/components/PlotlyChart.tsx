import { useEffect, useRef } from 'react';
import Plotly from 'plotly.js-dist-min';

interface PlotlyChartProps {
  data: Array<Record<string, unknown>>;
  layout: Record<string, unknown>;
  isDark: boolean;
  height?: number;
}

export function PlotlyChart({ data, layout, isDark, height = 320 }: PlotlyChartProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const latestRef = useRef<{
    data: Array<Record<string, unknown>>;
    layout: Record<string, unknown>;
  }>({ data, layout });

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const textColor = isDark ? '#e6edf7' : '#0f172a';
    const gridColor = isDark ? 'rgba(148, 163, 184, 0.16)' : 'rgba(15, 23, 42, 0.10)';

    const baseX = (layout.xaxis as Record<string, unknown> | undefined) ?? {};
    const baseY = (layout.yaxis as Record<string, unknown> | undefined) ?? {};

    const mergedLayout: Record<string, unknown> = {
      autosize: true,
      height,
      paper_bgcolor: 'rgba(0,0,0,0)',
      plot_bgcolor: 'rgba(0,0,0,0)',
      font: { color: textColor, family: 'Inter, system-ui, sans-serif', size: 12 },
      margin: { t: 40, r: 26, b: 56, l: 58 },
      legend: { orientation: 'h', y: -0.2, x: 0.5, xanchor: 'center' },
      ...layout,
      xaxis: {
        gridcolor: gridColor,
        zerolinecolor: gridColor,
        ...baseX,
      },
      yaxis: {
        gridcolor: gridColor,
        zerolinecolor: gridColor,
        ...baseY,
      },
    };

    latestRef.current = { data, layout: mergedLayout };

    void Plotly.react(el, data, mergedLayout, {
      responsive: true,
      displaylogo: false,
      displayModeBar: 'hover',
      modeBarButtonsToRemove: ['lasso2d', 'select2d'],
    });
  }, [data, layout, isDark, height]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      const latest = latestRef.current;
      void Plotly.react(el, latest.data, latest.layout, {
        responsive: true,
        displaylogo: false,
        modeBarButtonsToRemove: ['lasso2d', 'select2d'],
      });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    return () => {
      if (el) Plotly.purge(el);
    };
  }, []);

  return <div ref={containerRef} style={{ width: '100%', minHeight: `${height}px` }} />;
}
