import { useMemo } from 'react';
import type { VCDSignalTrace, VCDWaveform } from '../api/client';
import { PlotlyChart } from './PlotlyChart';

interface WaveformTabProps {
  isDark: boolean;
  waveform: VCDWaveform | null;
  sourceLabel: string;
  isLoading: boolean;
  errorText: string | null;
  onSimulateDefault: () => void;
}

const ORDERED_SIGNALS = ['clk', 'rst_n', 'in_valid', 'in_data', 'out_valid', 'out_data'];

function findSignal(waveform: VCDWaveform, name: string): VCDSignalTrace | null {
  if (waveform.signals[name]) return waveform.signals[name];
  const foundKey = Object.keys(waveform.signals).find(
    (k) => waveform.signals[k].name === name || k.endsWith(`.${name}`)
  );
  return foundKey ? waveform.signals[foundKey] : null;
}

function toNs(time: number, timescale: string): number {
  const ts = timescale.toLowerCase().trim();
  if (ts.includes('fs')) return time / 1_000_000;
  if (ts.includes('ps')) return time / 1000;
  if (ts.includes('ns')) return time;
  if (ts.includes('us')) return time * 1000;
  return time;
}

export function WaveformTab({
  isDark,
  waveform,
  sourceLabel,
  isLoading,
  errorText,
  onSimulateDefault,
}: WaveformTabProps) {
  const { plotData, plotLayout, orderedTraces, endNs } = useMemo(() => {
    if (!waveform) {
      return {
        plotData: [] as Array<Record<string, unknown>>,
        plotLayout: {} as Record<string, unknown>,
        orderedTraces: [] as VCDSignalTrace[],
        endNs: 0,
      };
    }

    const traces: VCDSignalTrace[] = [];
    for (const sigName of ORDERED_SIGNALS) {
      const sig = findSignal(waveform, sigName);
      if (sig) traces.push(sig);
    }
    if (traces.length === 0) {
      traces.push(...Object.values(waveform.signals).slice(0, 6));
    }

    const maxTimeNs = Math.max(
      toNs(waveform.end_time, waveform.timescale),
      ...traces.flatMap((t) => t.transitions.map((tr) => toNs(tr.time, waveform.timescale))),
      1
    );

    const data: Array<Record<string, unknown>> = [];
    const annotations: Array<Record<string, unknown>> = [];
    const laneHeight = 1.0;
    const laneGap = 0.45;
    const step = laneHeight + laneGap;
    const tickvals: number[] = [];
    const ticktext: string[] = [];

    const bitColors: Record<string, string> = isDark
      ? {
          clk: '#38bdf8',
          rst_n: '#f472b6',
          in_valid: '#a78bfa',
          out_valid: '#34d399',
          in_data: '#fbbf24',
          out_data: '#60a5fa',
        }
      : {
          clk: '#0284c7',
          rst_n: '#be185d',
          in_valid: '#6d28d9',
          out_valid: '#047857',
          in_data: '#b45309',
          out_data: '#1d4ed8',
        };

    traces.forEach((sig, idx) => {
      const baseY = (traces.length - 1 - idx) * step;
      tickvals.push(baseY + laneHeight * 0.5);
      ticktext.push(sig.width > 1 ? `${sig.name} [${sig.width - 1}:0]` : sig.name);

      const trList = sig.transitions;
      if (trList.length === 0) return;

      const color = bitColors[sig.name] ?? (isDark ? '#93c5fd' : '#2563eb');

      if (sig.width === 1) {
        const xs: number[] = [];
        const ys: number[] = [];
        const custom: string[] = [];
        for (const tr of trList) {
          const val = tr.int_val === 1 ? 1 : tr.int_val === 0 ? 0 : 0.5;
          xs.push(toNs(tr.time, waveform.timescale));
          ys.push(baseY + val * (laneHeight * 0.85));
          custom.push(`${sig.name} = ${tr.raw}`);
        }
        xs.push(maxTimeNs);
        ys.push(ys[ys.length - 1]);
        custom.push(custom[custom.length - 1]);

        data.push({
          type: 'scatter',
          mode: 'lines',
          name: sig.name,
          x: xs,
          y: ys,
          line: { shape: 'hv', width: 2.2, color },
          fill: 'tonexty',
          fillcolor: 'rgba(0,0,0,0)',
          text: custom,
          hovertemplate: '%{x:.1f} ns • %{text}<extra></extra>',
          showlegend: false,
        });
      } else {
        // Multi-bit bus rendered as step waveform + numeric value labels
        const intVals = trList.map((t) => (typeof t.int_val === 'number' ? t.int_val : 0));
        const minV = Math.min(...intVals);
        const maxV = Math.max(...intVals);
        const span = Math.max(maxV - minV, 1);

        const xs: number[] = [];
        const ys: number[] = [];
        const textVals: string[] = [];

        for (let i = 0; i < trList.length; i++) {
          const tr = trList[i];
          const tNs = toNs(tr.time, waveform.timescale);
          const v = typeof tr.int_val === 'number' ? tr.int_val : 0;
          const norm = maxV === minV ? 0.5 : (v - minV) / span;
          xs.push(tNs);
          ys.push(baseY + 0.08 + norm * (laneHeight * 0.78));
          textVals.push(
            `${sig.name} = ${v}${tr.hex_val ? ` (0x${tr.hex_val})` : ''}`
          );

          const nextNs =
            i + 1 < trList.length ? toNs(trList[i + 1].time, waveform.timescale) : maxTimeNs;
          if (nextNs - tNs >= maxTimeNs * 0.055) {
            annotations.push({
              x: (tNs + nextNs) / 2,
              y: baseY + laneHeight * 0.5,
              text: `<b>${v}</b>`,
              showarrow: false,
              font: {
                size: 10.5,
                color: isDark ? '#f8fafc' : '#0f172a',
              },
              bgcolor: isDark ? 'rgba(15, 23, 42, 0.88)' : 'rgba(255, 255, 255, 0.92)',
              bordercolor: color,
              borderwidth: 1,
              borderpad: 2,
            });
          }
        }
        xs.push(maxTimeNs);
        ys.push(ys[ys.length - 1]);
        textVals.push(textVals[textVals.length - 1]);

        data.push({
          type: 'scatter',
          mode: 'lines',
          name: `${sig.name} (bus)`,
          x: xs,
          y: ys,
          line: { shape: 'hv', width: 2.5, color },
          text: textVals,
          hovertemplate: '%{x:.1f} ns • %{text}<extra></extra>',
          showlegend: false,
        });
      }
    });

    const layout: Record<string, unknown> = {
      title: {
        text: `Gerçek VCD Dijital Zamanlama Diyagramı (0 → ${maxTimeNs.toFixed(0)} ns)`,
        font: { size: 13 },
      },
      xaxis: {
        title: { text: 'Zaman (ns)' },
        range: [0, maxTimeNs],
      },
      yaxis: {
        tickmode: 'array',
        tickvals,
        ticktext,
        range: [-0.25, traces.length * step - 0.15],
        showgrid: false,
      },
      annotations,
      margin: { t: 44, r: 22, b: 46, l: 112 },
      hovermode: 'closest',
    };

    return { plotData: data, plotLayout: layout, orderedTraces: traces, endNs: maxTimeNs };
  }, [waveform, isDark]);

  return (
    <div className="panel-wrap">
      <section className="card">
        <div className="control-bar">
          <div>
            <h2 className="card-title">Waveform Viewer — Gerçek <code>waves.vcd</code> İzleri</h2>
            <p className="card-sub">
              {waveform
                ? `Kaynak: ${sourceLabel} • timescale: ${waveform.timescale} • Pencere: 0–${endNs.toFixed(0)} ns`
                : 'Henüz yüklenmiş VCD yok. Varsayılan 16-bit 8-tap FIR simülasyonunu çalıştırarak gerçek dalga formunu getirin.'}
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            onClick={onSimulateDefault}
            disabled={isLoading}
          >
            {isLoading ? 'Simüle Ediliyor…' : waveform ? 'Yeniden Simüle Et (/verify)' : 'Varsayılan FIR’ı Simüle Et'}
          </button>
        </div>
      </section>

      {errorText && (
        <div className="banner error" role="status">
          <span>{errorText}</span>
        </div>
      )}

      {waveform ? (
        <>
          <section className="card" aria-label="Dijital zamanlama grafiği">
            <PlotlyChart data={plotData} layout={plotLayout} isDark={isDark} height={410} />
          </section>

          <section className="card" aria-label="VCD sinyal meta verileri">
            <h3 className="card-title" style={{ marginBottom: 8 }}>
              Ayrıştırılan Sinyal Özeti ({orderedTraces.length} kanal)
            </h3>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Sinyal</th>
                    <th>Scope</th>
                    <th className="num">Genişlik</th>
                    <th>Tip</th>
                    <th className="num">Geçiş Sayısı</th>
                    <th className="num">Son Değer</th>
                  </tr>
                </thead>
                <tbody>
                  {orderedTraces.map((sig) => {
                    const last = sig.transitions[sig.transitions.length - 1];
                    return (
                      <tr key={sig.name}>
                        <td className="mono">
                          <strong>{sig.name}</strong>
                        </td>
                        <td className="mono">{sig.scope || 'tb'}</td>
                        <td className="num">{sig.width} bit</td>
                        <td>{sig.signed ? 'signed' : 'unsigned'}</td>
                        <td className="num">{sig.transitions.length}</td>
                        <td className="num mono">
                          {last
                            ? last.int_val !== null
                              ? `${last.int_val}${last.hex_val && sig.width > 1 ? ` (0x${last.hex_val})` : ''}`
                              : last.raw
                            : '—'}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        </>
      ) : (
        <div className="empty-state">
          <p>
            Bir onarım çalıştırdığınızda veya <strong>Varsayılan FIR’ı Simüle Et</strong> butonuna tıkladığınızda gerçek
            <code>waves.vcd</code> dosyası burada 6 kanallı zamanlama grafiği olarak çizilir.
          </p>
        </div>
      )}
    </div>
  );
}
