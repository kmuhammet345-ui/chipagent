import { useMemo, useRef, useState, type ReactNode } from 'react';
import {
  YOSYS_SCALING_PRESETS,
  type SynthesisReport,
} from '../api/client';
import { PlotlyChart } from './PlotlyChart';

export interface ScalingRow {
  label: string;
  report: SynthesisReport;
}

interface SynthesisRtlTabProps {
  isDark: boolean;
  repairedRtl: string;
  initialRtl: string | null;
  rtlLabel: string;
  singleSynthesis: SynthesisReport | null;
  scalingRows: ScalingRow[];
  isScaling: boolean;
  scalingError: string | null;
  onRunScaling: () => void;
}

const VERILOG_TOKEN_RE =
  /(\/\/.*$|\$[a-zA-Z_][a-zA-Z0-9_]*|\b(?:module|endmodule|input|output|localparam|parameter|wire|reg|signed|always|posedge|negedge|if|else|begin|end|assign|for|integer|genvar|generate|endgenerate|localparam)\b|\b(?:\d+'[bhdBHD][0-9a-fA-F_xzXZ]+|\d+)\b)/gm;

function renderHighlightedLine(line: string, lineIdx: number) {
  const parts: ReactNode[] = [];
  let lastIndex = 0;
  VERILOG_TOKEN_RE.lastIndex = 0;
  let match: RegExpExecArray | null;
  let tokIdx = 0;

  while ((match = VERILOG_TOKEN_RE.exec(line)) !== null) {
    if (match.index > lastIndex) {
      parts.push(line.slice(lastIndex, match.index));
    }
    const tok = match[0];
    let cls = 'tok-kw';
    if (tok.startsWith('//')) {
      cls = 'tok-cmt';
    } else if (tok.startsWith('$')) {
      cls = 'tok-sys';
    } else if (/^\d/.test(tok)) {
      cls = 'tok-num';
    } else if (tok === 'wire' || tok === 'reg' || tok === 'signed' || tok === 'integer' || tok === 'genvar') {
      cls = 'tok-type';
    }
    parts.push(
      <span key={`${lineIdx}-${tokIdx++}`} className={cls}>
        {tok}
      </span>
    );
    lastIndex = match.index + tok.length;
  }
  if (lastIndex < line.length) {
    parts.push(line.slice(lastIndex));
  }
  return parts;
}

function legacyCopy(text: string): boolean {
  const previousFocus = document.activeElement as HTMLElement | null;
  const field = document.createElement('textarea');
  field.value = text;
  field.setAttribute('readonly', '');
  field.style.cssText = 'position:fixed;inset-block-start:0;opacity:0';
  document.body.append(field);
  field.select();
  try {
    return document.execCommand('copy');
  } finally {
    field.remove();
    previousFocus?.focus({ preventScroll: true });
  }
}

export function SynthesisRtlTab({
  isDark,
  repairedRtl,
  initialRtl,
  rtlLabel,
  singleSynthesis,
  scalingRows,
  isScaling,
  scalingError,
  onRunScaling,
}: SynthesisRtlTabProps) {
  const [viewMode, setViewMode] = useState<'repaired' | 'initial'>('repaired');
  const [copyMessage, setCopyMessage] = useState('');
  const [copyFailed, setCopyFailed] = useState(false);
  const timerRef = useRef<number | null>(null);
  const lastMsgRef = useRef('');

  const activeRtl =
    viewMode === 'initial' && initialRtl ? initialRtl : repairedRtl;

  const lines = useMemo(() => (activeRtl ? activeRtl.split(/\r?\n/) : []), [activeRtl]);

  const handleCopy = async () => {
    if (!activeRtl) return;
    if (timerRef.current !== null) window.clearTimeout(timerRef.current);

    let ok = false;
    try {
      await navigator.clipboard.writeText(activeRtl);
      ok = true;
    } catch {
      ok = legacyCopy(activeRtl);
    }

    let msg = ok ? '✓ Kopyalandı' : 'Kopyalama başarısız';
    if (msg === lastMsgRef.current) msg += '\u00A0';
    lastMsgRef.current = msg;

    setCopyFailed(!ok);
    setCopyMessage('');
    window.requestAnimationFrame(() => setCopyMessage(msg));

    timerRef.current = window.setTimeout(() => {
      setCopyMessage('');
      setCopyFailed(false);
    }, 2600);
  };

  const handleDownload = () => {
    if (!activeRtl) return;
    const blob = new Blob([activeRtl], { type: 'text/plain;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = viewMode === 'initial' ? 'fir_buggy.v' : 'fir_filter.v';
    a.click();
    URL.revokeObjectURL(url);
  };

  const scalingData = useMemo<Array<Record<string, unknown>>>(() => {
    if (scalingRows.length === 0) return [];
    const labels = scalingRows.map((r) => r.label);
    return [
      {
        type: 'bar',
        name: 'Flip-Flop (FF)',
        x: labels,
        y: scalingRows.map((r) => r.report.flip_flop_count),
        marker: { color: isDark ? '#38bdf8' : '#0284c7' },
        text: scalingRows.map((r) => String(r.report.flip_flop_count)),
        textposition: 'outside',
      },
      {
        type: 'bar',
        name: 'Kombinasyonel Kapı',
        x: labels,
        y: scalingRows.map((r) => r.report.combinational_gate_count),
        marker: { color: isDark ? '#fbbf24' : '#d97706' },
        text: scalingRows.map((r) => String(r.report.combinational_gate_count)),
        textposition: 'outside',
      },
      {
        type: 'bar',
        name: 'Toplam Gate Hücresi',
        x: labels,
        y: scalingRows.map((r) => r.report.total_gate_cells),
        marker: { color: isDark ? '#34d399' : '#059669' },
        text: scalingRows.map((r) => String(r.report.total_gate_cells)),
        textposition: 'outside',
      },
    ];
  }, [scalingRows, isDark]);

  const scalingLayout = useMemo<Record<string, unknown>>(
    () => ({
      barmode: 'group',
      title: {
        text: 'Gerçek Yosys Hücre Ölçeklemesi (synth; stat -json)',
        font: { size: 13 },
      },
      yaxis: {
        title: { text: 'Hücre Sayısı' },
        rangemode: 'tozero',
        range: [0, Math.max(4000, ...scalingRows.map((r) => r.report.total_gate_cells * 1.18))],
      },
      margin: { t: 40, r: 20, b: 76, l: 58 },
      legend: { orientation: 'h', y: -0.24, x: 0.5, xanchor: 'center' },
    }),
    [scalingRows]
  );

  return (
    <div className="panel-wrap">
      <div className="split-grid">
        {/* Left: Verilog RTL Viewer */}
        <section className="card" aria-label="Verilog RTL görüntüleyici">
          <div className="control-bar" style={{ marginBottom: 10 }}>
            <div>
              <h2 className="card-title">Verilog RTL Görüntüleyici</h2>
              <p className="card-sub">{activeRtl ? rtlLabel : 'Henüz RTL üretilmedi.'}</p>
            </div>
            <div className="control-group">
              {initialRtl && (
                <div className="mode-pills" role="group" aria-label="RTL sürüm seçimi">
                  <button
                    type="button"
                    className="mode-pill"
                    aria-pressed={viewMode === 'repaired'}
                    onClick={() => setViewMode('repaired')}
                  >
                    Onarılmış RTL
                  </button>
                  <button
                    type="button"
                    className="mode-pill"
                    aria-pressed={viewMode === 'initial'}
                    onClick={() => setViewMode('initial')}
                  >
                    Bozuk RTL
                  </button>
                </div>
              )}
              <span className="copy-wrap">
                <button
                  type="button"
                  className="btn btn-sm"
                  onClick={() => void handleCopy()}
                  disabled={!activeRtl}
                  aria-label="Verilog RTL kodunu panoya kopyala"
                >
                  Kopyala
                </button>
                <span
                  className="copy-tip"
                  role="status"
                  data-visible={copyMessage ? 'true' : 'false'}
                  data-failed={copyFailed ? 'true' : 'false'}
                >
                  {copyMessage}
                </span>
              </span>
              <button
                type="button"
                className="btn btn-sm"
                onClick={handleDownload}
                disabled={!activeRtl}
              >
                .v İndir
              </button>
            </div>
          </div>

          {activeRtl ? (
            <div className="code-shell" tabIndex={0} aria-label="Verilog kaynak kodu">
              <table className="code-table mono">
                <tbody>
                  {lines.map((line, idx) => (
                    <tr key={idx}>
                      <td className="code-ln">{idx + 1}</td>
                      <td className="code-text">{renderHighlightedLine(line, idx)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <div className="empty-state">
              <p>Onarım veya doğrulama çalıştırarak gerçek üretilen Verilog RTL kodunu inceleyin.</p>
            </div>
          )}
        </section>

        {/* Right: Real Yosys 3-Config Scaling */}
        <section className="card" aria-label="Yosys sentez ölçekleme karşılaştırması">
          <div className="control-bar" style={{ marginBottom: 10 }}>
            <div>
              <h2 className="card-title">Yosys Sentez Karşılaştırması</h2>
              <p className="card-sub">
                {YOSYS_SCALING_PRESETS.map((p) => p.label).join(' • ')} için gerçek{' '}
                <code>POST /synthesize</code> çıktısı.
              </p>
            </div>
            <button
              type="button"
              className="btn btn-primary btn-sm"
              onClick={onRunScaling}
              disabled={isScaling}
            >
              {isScaling ? 'Sentezleniyor…' : scalingRows.length > 0 ? 'Yeniden Sentezle' : '3 Konfigürasyonu Sentezle'}
            </button>
          </div>

          {scalingError && (
            <div className="banner error" role="status" style={{ marginBottom: 10 }}>
              <span>{scalingError}</span>
            </div>
          )}

          {scalingRows.length > 0 ? (
            <>
              <PlotlyChart data={scalingData} layout={scalingLayout} isDark={isDark} height={290} />
              <div className="table-wrap" style={{ marginTop: 10 }}>
                <table>
                  <thead>
                    <tr>
                      <th>Konfigürasyon</th>
                      <th className="num">ACC_W</th>
                      <th className="num">FF</th>
                      <th className="num">Comb</th>
                      <th className="num">Toplam Gate</th>
                      <th className="num">Wire</th>
                    </tr>
                  </thead>
                  <tbody>
                    {scalingRows.map((row) => (
                      <tr key={row.label}>
                        <td>
                          <strong>{row.label}</strong>
                        </td>
                        <td className="num mono">{row.report.acc_w}b</td>
                        <td className="num">{row.report.flip_flop_count}</td>
                        <td className="num">{row.report.combinational_gate_count}</td>
                        <td className="num">
                          <strong>{row.report.total_gate_cells}</strong>
                        </td>
                        <td className="num">{row.report.num_wire_bits}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="card-sub" style={{ marginTop: 8 }}>
                {scalingRows[0]?.report.yosys_version}
              </p>
            </>
          ) : singleSynthesis ? (
            <div>
              <div className="kpi-grid" style={{ marginBottom: 10 }}>
                <div className="kpi-card">
                  <div className="kpi-label">Toplam Gate</div>
                  <div className="kpi-value">{singleSynthesis.total_gate_cells}</div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Flip-Flop</div>
                  <div className="kpi-value">{singleSynthesis.flip_flop_count}</div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Kombinasyonel</div>
                  <div className="kpi-value">{singleSynthesis.combinational_gate_count}</div>
                </div>
              </div>
              <div className="empty-state">
                <p>
                  Yukarıdaki <strong>3 Konfigürasyonu Sentezle</strong> butonuna basarak 8/16/24-bit karşılaştırmalı bar
                  grafiğini gerçek Yosys çıktısıyla oluşturun.
                </p>
              </div>
            </div>
          ) : (
            <div className="empty-state">
              <p>
                <strong>3 Konfigürasyonu Sentezle</strong> butonuna tıklayarak <code>8-bit/4-tap</code>,{' '}
                <code>16-bit/8-tap</code> ve <code>24-bit/16-tap</code> için gerçek Yosys hücre sayılarını getirin.
              </p>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
